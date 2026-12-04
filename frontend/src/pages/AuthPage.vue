<script setup lang="ts">
import { NButton, NForm, NFormItem, NInput } from 'naive-ui'
import { computed, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ApiError, api, unwrap } from '../api/client'
import { refreshSession } from '../session'

const props = defineProps<{ mode: 'setup' | 'login' }>()
const route = useRoute()
const router = useRouter()

const form = reactive({ username: '', password: '', confirm: '' })
const error = ref('')
const busy = ref(false)
const isSetup = computed(() => props.mode === 'setup')

// 首次設定時建立管理員（後端同時登入），平時則登入；成功後回到原本要去的頁面。
async function submit() {
  error.value = ''
  if (isSetup.value && form.password !== form.confirm) {
    error.value = '兩次輸入的密碼不一致'
    return
  }
  busy.value = true
  const body = { username: form.username.trim(), password: form.password }
  try {
    await unwrap(isSetup.value ? api.POST('/api/auth/setup', { body }) : api.POST('/api/auth/login', { body }))
    await refreshSession()
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : '無法連線到伺服器'
    return
  } finally {
    busy.value = false
  }
  const next = typeof route.query.next === 'string' && route.query.next.startsWith('/') ? route.query.next : '/'
  router.replace(next)
}
</script>

<template>
  <div class="auth">
    <form class="card" @submit.prevent="submit">
      <h1 class="title">HearthIndex</h1>
      <p class="muted lead">
        {{ isSetup ? '建立管理員帳號。系統只有這一個帳號，忘記密碼時需在主機上執行重設指令。' : '登入以查看家中的設備與網路紀錄。' }}
      </p>
      <NForm label-placement="top" :show-require-mark="false">
        <NFormItem label="帳號" path="username">
          <NInput v-model:value="form.username" autocomplete="username" :input-props="{ name: 'username' }" />
        </NFormItem>
        <NFormItem label="密碼" path="password">
          <NInput
            v-model:value="form.password"
            type="password"
            show-password-on="click"
            :autocomplete="isSetup ? 'new-password' : 'current-password'"
            :input-props="{ name: 'password' }"
            :placeholder="isSetup ? '至少 12 個字元' : ''"
          />
        </NFormItem>
        <NFormItem v-if="isSetup" label="再次輸入密碼" path="confirm">
          <NInput v-model:value="form.confirm" type="password" autocomplete="new-password" :input-props="{ name: 'confirm' }" />
        </NFormItem>
      </NForm>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <NButton type="primary" attr-type="submit" block :loading="busy" :disabled="!form.username || !form.password">
        {{ isSetup ? '建立帳號' : '登入' }}
      </NButton>
    </form>
  </div>
</template>

<style scoped>
.auth {
  min-height: 100vh;
  display: grid;
  place-items: center;
  padding: 24px 16px;
  background: var(--brand);
}

.card {
  width: min(400px, 100%);
  background: var(--panel);
  border-radius: 10px;
  padding: 28px 28px 24px;
}

.title {
  font-size: 1.4rem;
}

.lead {
  margin: 6px 0 20px;
  font-size: 0.92rem;
}

.error {
  color: var(--danger);
  margin: 0 0 12px;
}
</style>
