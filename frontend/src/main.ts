import { createApp } from 'vue'
import App from './App.vue'
import { installFormA11y } from './formA11y'
import { bindDocumentTheme, preferences } from './preferences'
import { router } from './router'
import './style.css'

bindDocumentTheme(preferences)
createApp(App).use(router).mount('#app')
installFormA11y(document.body)
