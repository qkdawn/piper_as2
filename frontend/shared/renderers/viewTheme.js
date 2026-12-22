import {computed} from 'vue'
import {createGlobalState,useLocalStorage} from '@vueuse/core'

export const useTheme=createGlobalState(()=>useLocalStorage('as2_theme','dark'))
export const darkView=computed(()=>useTheme().value==='dark')
export const viewBackground=computed(()=>darkView.value?'#101720':'#f5f8fc')
