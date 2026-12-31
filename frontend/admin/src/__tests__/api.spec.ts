import { afterEach, describe, expect, it, vi } from 'vitest'
import { changePassword, getBranding } from '@/api/admin'
import {
  createHostedApp,
  deleteHostedApp,
  listHostedApps,
  renameHostedApp,
  saveHostedAppMetadata,
  updateHostedApp,
} from '@/api/apps'
import { listAuditEntries } from '@/api/audit'
import { backupDownloadUrl, createBackup, listBackups } from '@/api/backups'
import {
  createClient,
  deleteClient,
  listClients,
  revokeClient,
  rotateClient,
  updateClientExpiry,
} from '@/api/clients'
import {
  collectionExportUrl,
  createCollection,
  deleteCollection,
  importCollection,
  listCollections,
  updateSchemaVersion,
} from '@/api/collections'
import {
  deleteRecord,
  getRecord,
  getVersion,
  listRecords,
  listVersions,
  putRecord,
  restoreVersion,
} from '@/api/records'
import { setCsrfProvider } from '@/api/http'

function ok(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

afterEach(() => {
  setCsrfProvider(() => null)
  vi.unstubAllGlobals()
})

describe('resource API modules', () => {
  it('encodes collection and record ids in URLs and query parameters', async () => {
    const fetchMock = vi.fn().mockResolvedValue(ok({ items: [], total: 0, offset: 0, limit: 50 }))
    vi.stubGlobal('fetch', fetchMock)
    await listRecords('todo.tasks', { offset: 10, limit: 20, q: 'task-', deleted: 'include' })
    expect(fetchMock.mock.calls[0][0]).toBe(
      '/api/admin/collections/todo.tasks/records?offset=10&limit=20&q=task-&deleted=include',
    )

    const collection = 'my.collection'
    const recordId = 'id with space/中文'
    fetchMock.mockResolvedValueOnce(ok({ record: { id: recordId } }))
    await getRecord(collection, recordId)
    expect(fetchMock.mock.calls[1][0]).toBe(
      `/api/admin/collections/${encodeURIComponent(collection)}/records/${encodeURIComponent(recordId)}`,
    )
  })

  it('sends record write payloads with CSRF header and returns write results', async () => {
    setCsrfProvider(() => 'csrf-1')
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(ok({ status: 'applied', record: { rev: 2 } }))
      .mockResolvedValueOnce(ok({ status: 'applied', record: { deleted: true } }))
      .mockResolvedValueOnce(ok({ status: 'applied', record: { rev: 4 } }))
    vi.stubGlobal('fetch', fetchMock)

    const put = await putRecord('c', 'r', {
      base_rev: 1,
      payload: { nested: [1, 2] },
      mutation_id: 'mut-0001',
    })
    expect(put.record).toEqual({ rev: 2 })
    let [, init] = fetchMock.mock.calls[0]
    expect(init.method).toBe('PUT')
    expect(init.headers['X-CSRF-Token']).toBe('csrf-1')
    expect(JSON.parse(init.body)).toEqual({ base_rev: 1, payload: { nested: [1, 2] }, mutation_id: 'mut-0001' })

    await deleteRecord('c', 'r', { base_rev: 2, mutation_id: 'mut-0002' })
    ;[, init] = fetchMock.mock.calls[1]
    expect(init.method).toBe('POST')
    expect(fetchMock.mock.calls[1][0]).toBe('/api/admin/collections/c/records/r/delete')

    await restoreVersion('c', 'r', { version_rev: 1, base_rev: 3, mutation_id: 'mut-0003' })
    ;[, init] = fetchMock.mock.calls[2]
    expect(fetchMock.mock.calls[2][0]).toBe('/api/admin/collections/c/records/r/restore')
    expect(JSON.parse(init.body)).toEqual({ version_rev: 1, base_rev: 3, mutation_id: 'mut-0003' })
  })

  it('builds version queries and collection/client/backup endpoints', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => ok({}))
    vi.stubGlobal('fetch', fetchMock)
    await listVersions('c', 'r', { before_rev: 5, limit: 50 })
    expect(fetchMock.mock.calls[0][0]).toBe(
      '/api/admin/collections/c/records/r/versions?before_rev=5&limit=50',
    )
    await getVersion('c', 'r', 3)
    expect(fetchMock.mock.calls[1][0]).toBe('/api/admin/collections/c/records/r/versions/3')

    await listCollections()
    await createCollection({ name: 'c', mode: 'doc', schema_version: 1 })
    await updateSchemaVersion('c', 2)
    expect(fetchMock.mock.calls[4][0]).toBe('/api/admin/collections/c')
    expect(fetchMock.mock.calls[4][1].method).toBe('PATCH')
    expect(JSON.parse(fetchMock.mock.calls[4][1].body)).toEqual({ schema_version: 2 })
    await deleteCollection('c')
    expect(fetchMock.mock.calls[5][0]).toBe('/api/admin/collections/c')
    expect(fetchMock.mock.calls[5][1].method).toBe('DELETE')

    await listClients()
    await createClient({
      name: 'x',
      kind: 'app',
      collections: null,
      expires_at: '2099-01-01T00:00:00.000Z',
    })
    await revokeClient('cl_1')
    await rotateClient('cl_1')
    await updateClientExpiry('cl_1', '2099-01-01T00:00:00.000Z')
    await deleteClient('cl_1')
    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual(
      expect.arrayContaining([
        '/api/admin/clients',
        '/api/admin/clients/cl_1/revoke',
        '/api/admin/clients/cl_1/rotate',
        '/api/admin/clients/cl_1/expiry',
        '/api/admin/clients/cl_1',
      ]),
    )
    const expiryCall = fetchMock.mock.calls.find(
      (call) => call[0] === '/api/admin/clients/cl_1/expiry',
    )
    expect(expiryCall?.[1].method).toBe('PATCH')
    expect(JSON.parse(expiryCall?.[1].body)).toEqual({
      expires_at: '2099-01-01T00:00:00.000Z',
    })
    const deleteCall = fetchMock.mock.calls.find(
      (call) => call[0] === '/api/admin/clients/cl_1' && call[1].method === 'DELETE',
    )
    expect(deleteCall).toBeTruthy()

    await listBackups()
    await createBackup()
    expect(backupDownloadUrl('dataroost-20261225T080000Z.db')).toBe(
      '/api/admin/backups/dataroost-20261225T080000Z.db',
    )

    fetchMock.mockResolvedValueOnce(
      ok({
        apps: [
          {
            name: 'todo',
            title: 'Roost Todo',
            description: '示例',
            category: '示例',
            tags: ['待办'],
            icon: '✅',
            accent: '#2f5bea',
            badge: '示例',
            featured: true,
            order: 10,
            url: '/apps/todo/',
            updated_at: '2026-12-25T08:00:00.000Z',
            metadata_error: null,
          },
        ],
      }),
    )
    const apps = await listHostedApps()
    expect(fetchMock.mock.calls[fetchMock.mock.calls.length - 1]?.[0]).toBe('/api/admin/apps')
    expect(apps.apps[0]?.name).toBe('todo')

    fetchMock.mockResolvedValueOnce(ok({ name: 'Acme Data', description: '团队数据中枢' }))
    const branding = await getBranding()
    expect(fetchMock.mock.calls[fetchMock.mock.calls.length - 1]?.[0]).toBe('/api/branding')
    expect(branding).toEqual({ name: 'Acme Data', description: '团队数据中枢' })

    setCsrfProvider(() => 'csrf-pass')
    fetchMock.mockResolvedValueOnce(ok({ ok: true }))
    await changePassword({ current_password: 'old-password', new_password: 'new-password' })
    const passwordCall = fetchMock.mock.calls[fetchMock.mock.calls.length - 1]
    expect(passwordCall?.[0]).toBe('/api/admin/password')
    expect(passwordCall?.[1].method).toBe('POST')
    expect(JSON.parse(passwordCall?.[1].body)).toEqual({
      current_password: 'old-password',
      new_password: 'new-password',
    })
    expect(passwordCall?.[1].headers['X-CSRF-Token']).toBe('csrf-pass')

    fetchMock.mockResolvedValueOnce(ok({ app: { name: 'todo', title: 'Todo' } }))
    await saveHostedAppMetadata('todo', { title: 'Todo', tags: ['待办'] })
    const saveCall = fetchMock.mock.calls[fetchMock.mock.calls.length - 1]
    expect(saveCall?.[0]).toBe('/api/admin/apps/todo/metadata')
    expect(saveCall?.[1].method).toBe('PUT')
    expect(JSON.parse(saveCall?.[1].body)).toEqual({ title: 'Todo', tags: ['待办'] })

    setCsrfProvider(() => 'csrf-upload')
    fetchMock.mockResolvedValueOnce(ok({ app: { name: 'demo', title: 'Demo' } }))
    const uploadFile = new File(['<!doctype html>'], 'demo.html', { type: 'text/html' })
    await createHostedApp({ name: 'demo', file: uploadFile })
    const uploadCall = fetchMock.mock.calls[fetchMock.mock.calls.length - 1]
    expect(uploadCall?.[0]).toBe('/api/admin/apps?name=demo&filename=demo.html')
    expect(uploadCall?.[1].method).toBe('POST')
    expect(uploadCall?.[1].body).toBe(uploadFile)
    expect(uploadCall?.[1].headers['Content-Type']).toBe('text/html')
    expect(uploadCall?.[1].headers['X-CSRF-Token']).toBe('csrf-upload')

    fetchMock.mockResolvedValueOnce(ok({ app: { name: 'demo', title: 'Demo v2' } }))
    const updateFile = new File(['<!doctype html><title>Demo v2</title>'], 'demo-v2.html', {
      type: 'text/html',
    })
    await updateHostedApp({ name: 'demo', file: updateFile, overwriteMetadata: true })
    const updateCall = fetchMock.mock.calls[fetchMock.mock.calls.length - 1]
    expect(updateCall?.[0]).toBe(
      '/api/admin/apps/demo?filename=demo-v2.html&overwrite_metadata=true',
    )
    expect(updateCall?.[1].method).toBe('PUT')
    expect(updateCall?.[1].body).toBe(updateFile)
    expect(updateCall?.[1].headers['Content-Type']).toBe('text/html')
    expect(updateCall?.[1].headers['X-CSRF-Token']).toBe('csrf-upload')
  })

  it('supports collection export/import, app rename/delete and audit queries', async () => {
    setCsrfProvider(() => 'csrf-features')
    const fetchMock = vi.fn().mockImplementation(async () => ok({}))
    vi.stubGlobal('fetch', fetchMock)

    expect(collectionExportUrl('todo.tasks', 'ndjson')).toBe(
      '/api/admin/collections/todo.tasks/export?format=ndjson',
    )

    const importFile = new File(['{"format":"dataroost.collection.v1"}'], 'todo.json', {
      type: 'application/json',
    })
    await importCollection({ name: 'todo.copy', file: importFile, format: 'json', create: true })
    const importCall = fetchMock.mock.calls[0]
    expect(importCall?.[0]).toBe(
      '/api/admin/collections/todo.copy/import?format=json&create=true',
    )
    expect(importCall?.[1].method).toBe('POST')
    expect(importCall?.[1].body).toBe(importFile)
    expect(importCall?.[1].headers['Content-Type']).toBe('application/json')
    expect(importCall?.[1].headers['X-CSRF-Token']).toBe('csrf-features')

    await renameHostedApp('old.app', 'new.app')
    const renameCall = fetchMock.mock.calls[1]
    expect(renameCall?.[0]).toBe('/api/admin/apps/old.app/rename')
    expect(renameCall?.[1].method).toBe('POST')
    expect(JSON.parse(renameCall?.[1].body)).toEqual({ new_name: 'new.app' })
    expect(renameCall?.[1].headers['X-CSRF-Token']).toBe('csrf-features')

    await deleteHostedApp('new.app')
    const deleteCall = fetchMock.mock.calls[2]
    expect(deleteCall?.[0]).toBe('/api/admin/apps/new.app')
    expect(deleteCall?.[1].method).toBe('DELETE')
    expect(deleteCall?.[1].headers['X-CSRF-Token']).toBe('csrf-features')

    await listAuditEntries({ limit: 20, before_seq: 10, collection: 'todo.tasks', op: 'put', actor: 'admin' })
    const auditCall = fetchMock.mock.calls[3]
    expect(auditCall?.[0]).toBe(
      '/api/admin/audit?limit=20&before_seq=10&collection=todo.tasks&op=put&actor=admin',
    )
    expect(auditCall?.[1].method).toBe('GET')
  })
})
