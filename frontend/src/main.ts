import { createApp } from 'vue'
import App from './App.vue'
import { bindDocumentTheme, preferences } from './preferences'
import { router } from './router'
import './style.css'

bindDocumentTheme(preferences)
createApp(App).use(router).mount('#app')
