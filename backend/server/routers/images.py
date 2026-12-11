from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from server import capabilities, catalog_sync, settings_store, zone_access
from server.catalog import (
    canonical_ref,
    fetch_linuxserver_images,
    fetch_logo,
    split_ref,
    strip_markdown,
)
from server.deps import AdminUser, CurrentUser, DbSession
from server.icons import refresh_image_icons
from server.models import CatalogEntry, ImageUpdateState, Workspace, WorkspaceImage
from server.schemas import (
    CatalogAddIn,
    CatalogAddOut,
    CatalogEntryOut,
    CatalogHideIn,
    CatalogOut,
    CatalogSettingsIn,
    CatalogSkipOut,
    ImageAdminOut,
    ImageAdminUpdate,
    ImageBulkFailure,
    ImageBulkIn,
    ImageBulkOut,
    ImageConflictOut,
    ImageCreate,
    ImageDetailOut,
    ImageOut,
    ImageResolveIn,
    ImageUpdateCheckOut,
    ImageUpdateStateOut,
    ImageUpstreamOut,
    PullProgressOut,
    SyncResultOut,
    SyncStatusOut,
)

router = APIRouter(prefix="/api/images", tags=["images"])

_IMAGE_TYPES = ("desktop", "app", "browser")


def _aware(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _split(raw: Optional[str]) -> list[str]:
    return [p.strip() for p in (raw or "").split(",") if p.strip()]


def _entry_for(db: Session, image: WorkspaceImage) -> Optional[CatalogEntry]:
    if not image.catalog_key:
        return None
    return db.scalar(select(CatalogEntry).where(CatalogEntry.key == image.catalog_key))


def admin_out(db: Session, image: WorkspaceImage, entry: Optional[CatalogEntry] = None) -> ImageAdminOut:
    """ImageAdminOut for a row (``entry`` saves the lookup when the caller has it)."""
    if entry is None:
        entry = _entry_for(db, image)
    base = ImageOut.from_image(image).model_dump()
    explicit = capabilities.explicit(image)
    effective = capabilities.effective(image)
    conflicts = {}
    for field, up in catalog_sync.load_dict(image.conflicts).items():
        if field.startswith("cap:"):
            mine = effective.get(field[4:])
        else:
            mine = getattr(image, field, None)
        conflicts[field] = ImageConflictOut(mine=mine, upstream=up)
    if entry is not None:
        base_name, tag = entry.base_name, entry.tag
        upstream = ImageUpstreamOut(
            status=entry.status,
            version=entry.upstream_version,
            project_url=entry.project_url,
            github_url=entry.github_url,
            architectures=_split(entry.architectures),
            last_seen_at=_aware(entry.last_seen_at),
        )
    else:
        base_name, tag = split_ref(image.docker_image)
        upstream = None
    return ImageAdminOut(
        **base,
        catalog_key=image.catalog_key,
        base_name=base_name,
        tag=tag,
        upstream=upstream,
        overrides=catalog_sync.load_list(image.overrides),
        conflicts=conflicts,
        capabilities_explicit=explicit,
        capabilities_detected=catalog_sync.entry_detected(entry),
        capabilities_base=capabilities.base(image),
    )


def _entries_by_key(db: Session) -> dict[str, CatalogEntry]:
    return {e.key: e for e in db.scalars(select(CatalogEntry)).all()}


@router.get("", response_model=list[ImageOut])
def list_images(user: CurrentUser, db: DbSession):
    images = db.scalars(
        select(WorkspaceImage).where(WorkspaceImage.enabled.is_(True)).order_by(WorkspaceImage.name)
    ).all()
    return [ImageOut.from_image(i) for i in images]


@router.get("/manage", response_model=list[ImageAdminOut])
def list_images_admin(user: AdminUser, db: DbSession):
    """Every image row, enabled or not, with its catalog state (Admin → Images)."""
    entries = _entries_by_key(db)
    images = db.scalars(select(WorkspaceImage).order_by(WorkspaceImage.name)).all()
    return [admin_out(db, i, entries.get(i.catalog_key or "")) for i in images]


@router.get("/capabilities", response_model=dict[str, str])
def list_capabilities(user: CurrentUser):
    """Capability names and what each one means."""
    return dict(capabilities.CAPABILITIES)


@router.get("/pull-status", response_model=dict[int, str])
def images_pull_status(user: AdminUser, db: DbSession, zone_id: int = 0):
    """Local availability per image on a given zone: 'present', 'absent', or
    'pulling'. ``zone_id`` selects the node (0 = local control plane); each
    zone's daemon stores images independently.

    Checks run concurrently since each is a Docker daemon round-trip.
    """
    images = db.scalars(select(WorkspaceImage)).all()
    if not images:
        return {}

    from server.docker_manager import get_docker_manager
    dm = get_docker_manager(zone_id)

    results: dict[int, str] = {}
    with ThreadPoolExecutor(max_workers=min(8, len(images))) as ex:
        futures = {ex.submit(dm.pull_status, img.docker_image): img for img in images}
        for fut, img in futures.items():
            results[img.id] = fut.result()
    return results


@router.get("/availability", response_model=dict[int, str])
def images_availability(user: CurrentUser, db: DbSession, zone_id: int = 0):
    """Same answer as /pull-status, for enabled images only, readable by any
    user — the launch wizard warns when a pick still has to be downloaded."""
    if not zone_access.may_use(db, user, zone_id):
        raise HTTPException(status_code=404, detail="Zone not found")
    images = db.scalars(select(WorkspaceImage).where(WorkspaceImage.enabled.is_(True))).all()
    if not images:
        return {}
    from server.docker_manager import get_docker_manager

    dm = get_docker_manager(zone_id)
    with ThreadPoolExecutor(max_workers=min(8, len(images))) as ex:
        futures = {ex.submit(dm.pull_status, img.docker_image): img for img in images}
        return {img.id: fut.result() for fut, img in futures.items()}


@router.get("/details", response_model=dict[int, ImageDetailOut])
def images_details(user: AdminUser, db: DbSession, zone_id: int = 0):
    """Per-image local state on a zone for the Images admin page: pulled or not,
    on-disk size, when it was last pulled, live pull progress, and how many
    workspaces use it."""
    images = db.scalars(select(WorkspaceImage)).all()
    if not images:
        return {}
    usage = dict(
        db.execute(select(Workspace.image_id, func.count()).group_by(Workspace.image_id)).all()
    )
    from server.docker_manager import get_docker_manager, pull_progress

    dm = get_docker_manager(zone_id)

    def one(img):
        progress = pull_progress(zone_id, img.docker_image)
        info = dm.image_info(img.docker_image)
        status_ = "pulling" if (progress or dm.is_pulling(img.docker_image)) else ("present" if info else "absent")
        return ImageDetailOut(
            status=status_,
            size=info["size"] if info else None,
            updated_at=info["updated_at"] if info else None,
            workspace_count=usage.get(img.id, 0),
            pull_progress=PullProgressOut(**progress) if progress else None,
        )

    with ThreadPoolExecutor(max_workers=min(8, len(images))) as ex:
        futures = {ex.submit(one, img): img for img in images}
        return {img.id: fut.result() for fut, img in futures.items()}


# ── Update checks ─────────────────────────────────────────────────────────────

@router.get("/updates", response_model=dict[int, ImageUpdateStateOut])
def image_updates(user: AdminUser, db: DbSession, zone_id: int = 0):
    """The cached update check of every image on a zone (from the scheduled
    checks, Check for updates, or a single image's check)."""
    states = db.scalars(select(ImageUpdateState).where(ImageUpdateState.zone_id == zone_id)).all()
    return {
        s.image_id: ImageUpdateStateOut(
            up_to_date=s.up_to_date, checked_at=_aware(s.checked_at), local_digest=s.local_digest,
            remote_digest=s.remote_digest, detail=s.detail,
        )
        for s in states
    }


@router.post("/check-updates")
def check_updates(user: AdminUser, db: DbSession, bg: BackgroundTasks, zone_id: int = 0):
    """Check every image on a zone for a newer registry copy, in the background.
    Poll GET /updates for the answers."""
    count = db.scalar(select(func.count()).select_from(WorkspaceImage)) or 0
    bg.add_task(catalog_sync.run_update_checks, [zone_id])
    return {"queued": count}


@router.post("/update-outdated")
def update_outdated(user: AdminUser, db: DbSession, bg: BackgroundTasks, zone_id: int = 0):
    """Pull every image the last check found outdated on a zone, one after
    another, in the background (then re-check them)."""
    ids = list(db.scalars(
        select(ImageUpdateState.image_id).where(
            ImageUpdateState.zone_id == zone_id, ImageUpdateState.up_to_date.is_(False)
        )
    ).all())
    if ids:
        bg.add_task(catalog_sync.update_outdated, zone_id, ids)
    return {"queued": len(ids)}


@router.post("/{image_id}/check-update", response_model=ImageUpdateCheckOut)
def check_image_update(image_id: int, user: AdminUser, db: DbSession, zone_id: int = 0):
    """Compare the local copy's digest with what the registry serves at the tag
    now (anonymous lookup, so private images come back as unknown). The answer
    is cached for GET /updates."""
    image = db.get(WorkspaceImage, image_id)
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")
    from server.docker_manager import get_docker_manager

    outcome = catalog_sync.check_image(get_docker_manager(zone_id), image.docker_image)
    catalog_sync.store_check(db, image.id, zone_id, outcome)
    db.commit()
    if outcome is None:
        return ImageUpdateCheckOut(up_to_date=None, detail="Not downloaded on this zone")
    return ImageUpdateCheckOut(**outcome)


@router.post("/{image_id}/pull")
def pull_image(image_id: int, user: AdminUser, db: DbSession, bg: BackgroundTasks, zone_id: int = 0):
    """Manually pull an image onto a zone in the background (zone_id selects the
    node, 0 = local). Poll /pull-status?zone_id=N for progress."""
    image = db.get(WorkspaceImage, image_id)
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")

    from server.docker_manager import get_docker_manager
    dm = get_docker_manager(zone_id)
    if dm.is_pulling(image.docker_image):
        return {"status": "pulling"}
    bg.add_task(dm.pull_image_blocking, image.docker_image)
    return {"status": "pulling"}


# ── Catalog ───────────────────────────────────────────────────────────────────

def _sync_status(db: Session) -> SyncStatusOut:
    return SyncStatusOut(**catalog_sync.status(db))


@router.post("/sync", response_model=SyncResultOut)
async def sync_images(user: AdminUser, db: DbSession, reset: bool = False):
    """Sync the catalog from LinuxServer.io now (admin only); see
    server.catalog_sync. ``reset=true`` drops every image's overrides and
    conflicts and applies upstream ("Reset to upstream"). 409 while a sync runs.
    A failed sync answers 200 with ``ok: false`` and changes nothing."""
    try:
        # Looked up at call time so tests can swap the module-level fetcher.
        return await catalog_sync.run_sync(db, reset=reset, fetch=fetch_linuxserver_images)
    except catalog_sync.SyncBusy:
        raise HTTPException(status_code=409, detail="A catalog sync is already running")


@router.get("/sync-status", response_model=SyncStatusOut)
def sync_status(user: AdminUser, db: DbSession):
    return _sync_status(db)


@router.get("/catalog", response_model=CatalogOut)
def get_catalog(user: AdminUser, db: DbSession):
    """Every catalog entry (hidden, removed and deprecated ones included) with
    the image it was added as, plus the sync status."""
    baseline = catalog_sync.baseline_at(db)
    linked: dict[str, WorkspaceImage] = {}
    for row in db.scalars(
        select(WorkspaceImage).where(WorkspaceImage.catalog_key.is_not(None)).order_by(WorkspaceImage.id)
    ).all():
        linked.setdefault(row.catalog_key, row)
    entries = db.scalars(select(CatalogEntry).order_by(CatalogEntry.featured.desc(), CatalogEntry.name)).all()
    out = []
    for e in entries:
        row = linked.get(e.key)
        out.append(CatalogEntryOut(
            key=e.key, base_name=e.base_name, tag=e.tag, tag_desc=e.tag_desc, name=e.name,
            image_type=e.image_type, category=_split(e.category), description=e.description,
            logo_url=e.logo_url, project_url=e.project_url, github_url=e.github_url,
            architectures=_split(e.architectures), capabilities=catalog_sync.entry_capabilities(e),
            status=e.status, hidden=e.hidden, featured=e.featured, is_new=catalog_sync.is_new(e, baseline),
            first_seen_at=_aware(e.first_seen_at), image_id=row.id if row else None,
            image_enabled=row.enabled if row else None, stars=e.stars, monthly_pulls=e.monthly_pulls,
        ))
    return CatalogOut(entries=out, sync=_sync_status(db))


@router.post("/catalog/add", response_model=CatalogAddOut)
async def add_from_catalog(body: CatalogAddIn, user: AdminUser, db: DbSession):
    """Add images for catalog entries (unhiding them). Entries already added,
    removed upstream, or whose name another image uses are skipped."""
    entries = _entries_by_key(db)
    names = set(db.scalars(select(WorkspaceImage.name)).all())
    skipped: list[CatalogSkipOut] = []
    added_keys: list[str] = []
    for key in dict.fromkeys(body.keys):
        entry = entries.get(key)
        if entry is None:
            skipped.append(CatalogSkipOut(key=key, reason="not in the catalog"))
            continue
        entry.hidden = False
        if entry.status == "removed":
            skipped.append(CatalogSkipOut(key=key, reason="removed upstream"))
            continue
        reason = catalog_sync.add_entry_image(db, entry, body.enabled, names)
        if reason:
            skipped.append(CatalogSkipOut(key=key, reason=reason))
        else:
            added_keys.append(key)
    db.commit()
    if added_keys:
        await refresh_image_icons(db, only_missing=True)
    rows = db.scalars(select(WorkspaceImage).where(WorkspaceImage.catalog_key.in_(added_keys))).all()
    return CatalogAddOut(added=[admin_out(db, r, entries.get(r.catalog_key or "")) for r in rows], skipped=skipped)


@router.post("/catalog/hide")
def hide_catalog_entries(body: CatalogHideIn, user: AdminUser, db: DbSession):
    """Hide entries (a sync never adds a hidden entry) or show them again."""
    updated = 0
    for entry in db.scalars(select(CatalogEntry).where(CatalogEntry.key.in_(body.keys))).all():
        if entry.hidden != body.hidden:
            entry.hidden = body.hidden
            updated += 1
    db.commit()
    return {"updated": updated}


@router.put("/catalog/settings", response_model=SyncStatusOut)
def catalog_settings(body: CatalogSettingsIn, user: AdminUser, db: DbSession):
    settings_store.set_setting(db, settings_store.KEY_CATALOG_SYNC_INTERVAL_HOURS, str(body.interval_hours))
    settings_store.set_setting(db, settings_store.KEY_CATALOG_AUTO_ADD, body.auto_add)
    return _sync_status(db)


# ── Image rows ────────────────────────────────────────────────────────────────

@router.post("", response_model=ImageOut, status_code=status.HTTP_201_CREATED)
async def create_image(body: ImageCreate, user: AdminUser, db: DbSession):
    if body.image_type not in _IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="image_type must be 'desktop', 'app', or 'browser'")
    image = WorkspaceImage(**body.model_dump())
    # Auto-fetch the project logo for LinuxServer images when none was provided.
    if not image.logo_url:
        image.logo_url = await fetch_logo(image.docker_image)
    db.add(image)
    db.commit()
    db.refresh(image)
    # Bake the watermarked PWA icon from the logo (best-effort, off the launch path).
    if image.logo_url:
        await refresh_image_icons(db, only_missing=True)
        db.refresh(image)
    return ImageOut.from_image(image)


def _same_as_upstream(field: str, value, up) -> bool:
    if value == up:
        return True
    return field == "description" and value is not None and strip_markdown(value) == up


@router.patch("/{image_id}", response_model=ImageAdminOut)
async def update_image(image_id: int, body: ImageAdminUpdate, user: AdminUser, db: DbSession):
    """Edit an image. On a catalog image, a synced field set away from upstream
    becomes an override (a sync won't touch it); set back to the upstream value
    it stops being one. ``capabilities`` sets explicit values ({name: bool},
    null = back to the detected/base value) the same way (``cap:<name>``)."""
    image = db.get(WorkspaceImage, image_id)
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")
    if body.image_type is not None and body.image_type not in _IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="image_type must be 'desktop', 'app', or 'browser'")
    caps_in = body.capabilities
    if caps_in is not None:
        unknown = sorted(set(caps_in) - set(capabilities.CAPABILITIES))
        if unknown:
            raise HTTPException(status_code=400, detail=f"Unknown capabilities: {', '.join(unknown)}")
    fields = body.model_dump(exclude_none=True, exclude={"capabilities"})
    # An optional text field is cleared by an empty string or an explicit null
    # (the SPA sends null); a field left out stays unchanged.
    sent = body.model_dump(exclude_unset=True)
    for field in ("url_env", "description", "logo_url", "category"):
        if field in sent and sent[field] is None:
            fields[field] = None
        elif field in fields and isinstance(fields[field], str) and not fields[field].strip():
            fields[field] = None
    if "name" in fields:
        fields["name"] = fields["name"].strip()
        if not fields["name"]:
            raise HTTPException(status_code=400, detail="Name must not be empty")
        clash = db.scalar(select(WorkspaceImage.id).where(
            WorkspaceImage.name == fields["name"], WorkspaceImage.id != image.id
        ))
        if clash:
            raise HTTPException(status_code=409, detail="An image with that name already exists")

    entry = _entry_for(db, image)
    if "docker_image" in fields and image.catalog_key and canonical_ref(fields["docker_image"]) != image.catalog_key:
        # Another image now: it is no longer the catalog entry's (a later sync
        # links it to the entry it matches, if any).
        image.catalog_key = None
        image.overrides = None
        image.conflicts = None
        entry = None
    overrides = set(catalog_sync.load_list(image.overrides))
    conflicts = catalog_sync.load_dict(image.conflicts)

    # A changed logo invalidates the baked (watermarked) PWA icon — clear it so
    # it's re-baked below from the new source.
    logo_changed = "logo_url" in fields and fields["logo_url"] != image.logo_url
    for field, value in fields.items():
        if entry is not None and field in catalog_sync.SYNC_FIELDS:
            up = catalog_sync.upstream_value(entry, field)
            if _same_as_upstream(field, value, up):
                overrides.discard(field)
                conflicts.pop(field, None)
            elif value != getattr(image, field):
                overrides.add(field)
        setattr(image, field, value)
    if logo_changed:
        image.icon_png = None

    if caps_in:
        explicit = capabilities.explicit(image)
        detected = catalog_sync.entry_detected(entry)
        for name, value in caps_in.items():
            key = f"cap:{name}"
            if entry is None:
                if value is None:
                    explicit.pop(name, None)
                else:
                    explicit[name] = value
                continue
            up = catalog_sync.upstream_cap(image, detected, name)
            if value is None or value == up:
                overrides.discard(key)
                conflicts.pop(key, None)
                explicit.pop(name, None)
                if name in detected:
                    explicit[name] = detected[name]
            else:
                explicit[name] = value
                overrides.add(key)
        image.capabilities = capabilities.dump(explicit)
    if entry is not None:
        image.overrides = catalog_sync.dump_list(overrides)
        image.conflicts = catalog_sync.dump_dict(conflicts)
    db.commit()
    db.refresh(image)
    if logo_changed and image.logo_url:
        await refresh_image_icons(db, only_missing=True)
        db.refresh(image)
    return admin_out(db, image, entry)


@router.post("/{image_id}/resolve", response_model=ImageAdminOut)
def resolve_conflict(image_id: int, body: ImageResolveIn, user: AdminUser, db: DbSession):
    """Settle a conflict (``field`` null = all of them): ``upstream`` applies the
    upstream value and drops the override; ``mine`` keeps the value and the
    override, dropping only the conflict. ``upstream`` also works on an
    overridden field with no conflict: Edit's "reset to upstream"."""
    image = db.get(WorkspaceImage, image_id)
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")
    entry = _entry_for(db, image)
    conflicts = catalog_sync.load_dict(image.conflicts)
    overrides = set(catalog_sync.load_list(image.overrides))
    if body.field is not None and body.field not in conflicts and not (
        body.use == "upstream" and body.field in overrides
    ):
        raise HTTPException(status_code=404, detail="No such conflict")
    fields = [body.field] if body.field is not None else list(conflicts)
    for field in fields:
        conflicts.pop(field, None)
        if body.use == "mine":
            continue
        overrides.discard(field)
        if entry is None:
            continue
        if field.startswith("cap:"):
            name = field[4:]
            explicit = capabilities.explicit(image)
            explicit.pop(name, None)
            detected = catalog_sync.entry_detected(entry)
            if name in detected:
                explicit[name] = detected[name]
            image.capabilities = capabilities.dump(explicit)
        elif field in catalog_sync.SYNC_FIELDS:
            up = catalog_sync.upstream_value(entry, field)
            if field == "name":
                clash = db.scalar(select(WorkspaceImage.id).where(
                    WorkspaceImage.name == up, WorkspaceImage.id != image.id
                ))
                if clash:
                    raise HTTPException(status_code=409, detail=f"Another image is named {up!r}")
            if field == "logo_url" and up != image.logo_url:
                image.icon_png = None
            setattr(image, field, up)
    image.overrides = catalog_sync.dump_list(overrides)
    image.conflicts = catalog_sync.dump_dict(conflicts)
    db.commit()
    db.refresh(image)
    return admin_out(db, image, entry)


def _remove_docker_image(docker_image: str, zone_id: int = 0) -> None:
    """Best-effort delete of an image on a zone's daemon, raising HTTP errors on
    conflict. Shared by the catalog delete (remove_image=true) and the image-only
    delete. 'absent' is treated as success (idempotent — nothing to remove).
    """
    from server.docker_manager import get_docker_manager

    result = get_docker_manager(zone_id).remove_image(docker_image)
    if result == "in_use":
        raise HTTPException(
            status_code=409,
            detail="That image is in use by a container and can't be removed. "
            "Stop/purge the workspaces using it first.",
        )
    if result == "error":
        raise HTTPException(status_code=502, detail="Failed to remove the Docker image")


@router.delete("/{image_id}/image")
def remove_image_layers(image_id: int, user: AdminUser, db: DbSession, zone_id: int = 0):
    """Delete the Docker image from a zone's daemon but keep the catalog entry
    (zone_id selects the node, 0 = local).

    The entry stays so the admin can re-pull it later; its pull-status flips
    back to 'absent' for that zone.
    """
    image = db.get(WorkspaceImage, image_id)
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")
    _remove_docker_image(image.docker_image, zone_id)
    return {"status": "removed"}


def _delete_row(db: Session, image: WorkspaceImage, remove_image: bool, zone_id: int) -> None:
    """Delete an image row (the caller commits). With remove_image, the Docker
    image goes first so an in-use conflict leaves the row intact. A catalog
    image's entry is hidden so the sync doesn't bring it back."""
    if remove_image:
        _remove_docker_image(image.docker_image, zone_id)
    key = image.catalog_key
    for state in db.scalars(select(ImageUpdateState).where(ImageUpdateState.image_id == image.id)).all():
        db.delete(state)
    db.delete(image)
    db.flush()
    if key and not db.scalar(select(WorkspaceImage.id).where(WorkspaceImage.catalog_key == key).limit(1)):
        entry = db.scalar(select(CatalogEntry).where(CatalogEntry.key == key))
        if entry is not None:
            entry.hidden = True


@router.post("/bulk", response_model=ImageBulkOut)
def bulk_images(body: ImageBulkIn, user: AdminUser, db: DbSession):
    """Enable, disable or delete several images; each one succeeds or fails on
    its own."""
    out = ImageBulkOut()
    for image_id in dict.fromkeys(body.ids):
        image = db.get(WorkspaceImage, image_id)
        if image is None:
            out.failed.append(ImageBulkFailure(id=image_id, detail="Image not found"))
            continue
        try:
            if body.action == "delete":
                _delete_row(db, image, body.remove_image, body.zone_id)
            else:
                image.enabled = body.action == "enable"
            db.commit()
        except HTTPException as exc:
            db.rollback()
            out.failed.append(ImageBulkFailure(id=image_id, detail=str(exc.detail)))
            continue
        except Exception as exc:
            db.rollback()
            out.failed.append(ImageBulkFailure(id=image_id, detail=f"{type(exc).__name__}: {exc}"))
            continue
        out.done.append(image_id)
    return out


@router.delete("/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_image(
    image_id: int, user: AdminUser, db: DbSession, remove_image: bool = False, zone_id: int = 0
):
    """Delete a catalog entry. With remove_image=true, also docker-rm the image
    from the given zone's daemon (zone_id, 0 = local).

    When remove_image is set, the image is removed first so an in-use conflict
    aborts the whole operation (the catalog entry is left intact rather than
    leaving a dangling entry whose image couldn't be deleted). An image added
    from the catalog hides its entry: a sync won't add it again until it is
    added back from Browse catalog.
    """
    image = db.get(WorkspaceImage, image_id)
    if not image:
        raise HTTPException(status_code=404, detail="Image not found")
    _delete_row(db, image, remove_image, zone_id)
    db.commit()
