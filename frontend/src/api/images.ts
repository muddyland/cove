import { api } from './client'
import type {
  CatalogAddResult, CatalogResponse, CatalogSettings, ImageAdmin, ImageBulkAction, ImageBulkResult,
  ImageDetail, ImagePatch, ImageUpdateCheck, ImageUpdateState, SyncResult, SyncStatus, WorkspaceImage,
} from '@/types'

export const imagesApi = {
  // Any user: the ENABLED images (launch wizard, clone, sign-in pickers).
  list: () => api.get<WorkspaceImage[]>('/images'),
  // Admin: every image, enabled or not, with its catalog link, overrides and
  // conflicts. Admin → Images must use this: `list` drops disabled rows.
  manage: () => api.get<ImageAdmin[]>('/images/manage'),
  create: (payload: { name: string; docker_image: string; image_type: string; description?: string; internal_port?: number; url_env?: string; logo_url?: string }) =>
    api.post<ImageAdmin>('/images', payload),
  // Capabilities: {name: true|false|null}; null clears the explicit value.
  update: (id: number, payload: ImagePatch) =>
    api.patch<ImageAdmin>(`/images/${id}`, payload),
  // Settle conflicts on a catalog-linked image. field null = all of them.
  // 'upstream' applies upstream's value and drops the override; 'mine' keeps
  // the admin's value (and the override) and drops the conflict.
  resolve: (id: number, field: string | null, use: 'upstream' | 'mine') =>
    api.post<ImageAdmin>(`/images/${id}/resolve`, { field, use }),
  // Delete the catalog entry (global). With removeImage, also `docker image rm` it
  // on the given zone's daemon (zone 0 = local control plane). A catalog-linked
  // image's entry becomes hidden, so sync won't bring it back.
  remove: (id: number, removeImage = false, zoneId = 0) =>
    api.delete(`/images/${id}?zone_id=${zoneId}${removeImage ? '&remove_image=true' : ''}`),
  // Delete the downloaded Docker image on a zone only, keeping the catalog entry.
  removeImageOnly: (id: number, zoneId = 0) => api.delete(`/images/${id}/image?zone_id=${zoneId}`),
  bulk: (ids: number[], action: ImageBulkAction, opts: { removeImage?: boolean; zoneId?: number } = {}) =>
    api.post<ImageBulkResult>('/images/bulk', {
      ids,
      action,
      ...(opts.removeImage ? { remove_image: true } : {}),
      ...(opts.zoneId !== undefined ? { zone_id: opts.zoneId } : {}),
    }),
  // Run a catalog sync now (409 while one is running). reset=true clears every
  // override and conflict and re-applies upstream ("Reset to upstream").
  sync: (reset = false) => api.post<SyncResult>(`/images/sync${reset ? '?reset=true' : ''}`),
  syncStatus: () => api.get<SyncStatus>('/images/sync-status'),
  // The discovered upstream catalog (Browse catalog), with the sync status.
  catalog: () => api.get<CatalogResponse>('/images/catalog'),
  // Add entries as images (unhides them). enabled=false adds them disabled.
  catalogAdd: (keys: string[], enabled = true) =>
    api.post<CatalogAddResult>('/images/catalog/add', { keys, enabled }),
  catalogHide: (keys: string[], hidden: boolean) =>
    api.post<{ updated: number }>('/images/catalog/hide', { keys, hidden }),
  saveCatalogSettings: (settings: CatalogSettings) =>
    api.put<SyncStatus>('/images/catalog/settings', settings),
  // Any user: {capability name: description}.
  capabilities: () => api.get<Record<string, string>>('/images/capabilities'),
  // Cached registry checks for the images on a zone, keyed by image id.
  updates: (zoneId = 0) => api.get<Record<number, ImageUpdateState>>(`/images/updates?zone_id=${zoneId}`),
  // Background jobs on a zone: check every present image / pull every outdated one.
  checkUpdates: (zoneId = 0) => api.post<{ queued: number }>(`/images/check-updates?zone_id=${zoneId}`),
  updateOutdated: (zoneId = 0) => api.post<{ queued: number }>(`/images/update-outdated?zone_id=${zoneId}`),
  // Download state is per-zone: the catalog is shared, but whether an image is
  // pulled (and the pull/remove actions) target one zone's daemon.
  pullStatus: (zoneId = 0) =>
    api.get<Record<number, ImagePullStatus>>(`/images/pull-status?zone_id=${zoneId}`),
  // Any user: is each enabled image already on the zone? (launch wizard hint)
  availability: (zoneId = 0) =>
    api.get<Record<number, ImagePullStatus>>(`/images/availability?zone_id=${zoneId}`),
  // Admin: size / last pulled / usage / live pull progress per image on a zone.
  details: (zoneId = 0) => api.get<Record<number, ImageDetail>>(`/images/details?zone_id=${zoneId}`),
  checkUpdate: (id: number, zoneId = 0) =>
    api.post<ImageUpdateCheck>(`/images/${id}/check-update?zone_id=${zoneId}`),
  pull: (id: number, zoneId = 0) =>
    api.post<{ status: ImagePullStatus }>(`/images/${id}/pull?zone_id=${zoneId}`),
}

export type ImagePullStatus = 'present' | 'absent' | 'pulling'
