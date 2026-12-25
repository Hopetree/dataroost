import { defineStore } from 'pinia'
import { ref } from 'vue'
import { getBranding } from '@/api/admin'
import type { BrandingInfo } from '@/api/types'

const DEFAULT_BRANDING: BrandingInfo = { name: 'DataRoost', description: '本地数据中枢' }

export const useBrandingStore = defineStore('branding', () => {
  const name = ref(DEFAULT_BRANDING.name)
  const description = ref(DEFAULT_BRANDING.description)
  const loaded = ref(false)

  async function load(): Promise<void> {
    try {
      const data = await getBranding()
      if (typeof data.name === 'string' && data.name.trim()) {
        name.value = data.name.trim()
      }
      if (typeof data.description === 'string' && data.description.trim()) {
        description.value = data.description.trim()
      }
    } catch {
      // Keep the built-in defaults when the branding endpoint is unavailable.
    } finally {
      loaded.value = true
    }
  }

  return { name, description, loaded, load }
})
