<script setup>
import { computed, defineAsyncComponent, onMounted, ref, watch } from 'vue'
import { ArrowLeftRight, BookOpen, ChevronDown, PanelLeft, School, Wifi, WifiOff, X } from 'lucide-vue-next'
import { allPages, teaching, groups, tasks, collections } from './catalog'
import { login, logout, restoreSession, health, mode, notify, toast, user } from './client'
import ChatDesk from './ChatDesk.vue'
import EduHome from './EduHome.vue'

const LessonDesk = defineAsyncComponent(() => import('./LessonDesk.vue'))
const TaskDesk = defineAsyncComponent(() => import('./TaskDesk.vue'))
const SlideStudio = defineAsyncComponent(() => import('./SlideStudio.vue'))
const EssayDesk = defineAsyncComponent(() => import('./EssayDesk.vue'))
const MicroDesk = defineAsyncComponent(() => import('./MicroDesk.vue'))
const QuizDesk = defineAsyncComponent(() => import('./QuizDesk.vue'))
const RecordsDesk = defineAsyncComponent(() => import('./RecordsDesk.vue'))
const FitnessDesk = defineAsyncComponent(() => import('./FitnessDesk.vue'))

function readRoute() {
  const [path, query] = location.hash.slice(1).split('?', 2)
  const id = path.split('/').filter(Boolean)[0] || 'chat'
  if (id === 'edu-chat') {
    history.replaceState(null, '', '#/chat')
    return {id:'chat', status:''}
  }
  return {id, status:new URLSearchParams(query).get('status') || ''}
}
const currentRoute = readRoute()
const route = ref(currentRoute.id)
const routeStatus = ref(currentRoute.status)
const menu = ref(false)
const profile = ref(false)
const error = ref('')
const busy = ref(false)
const checking = ref(true)
const username = ref('')
const password = ref('')
const lessonSeed = ref(null)
const teachingNav = teaching.filter(item => !item.hiddenInNav)
const teachingArea = computed(() => teaching.some(page => page.id === route.value))
const page = computed(() => allPages.find(p => p.id === route.value) || teaching[0])
watch(() => user.value?.id, () => { lessonSeed.value = null })

window.addEventListener('hashchange', () => {
  const next = readRoute()
  route.value = allPages.some(item => item.id === next.id) ? next.id : 'chat'
  routeStatus.value = next.status
  menu.value = false
})

function go(id, {status = ''} = {}) {
  route.value = id
  routeStatus.value = status
  location.hash = '/' + id + (status ? '?' + new URLSearchParams({status}) : '')
  menu.value = false
}

async function enter() {
  busy.value = true
  error.value = ''
  try {
    await login(username.value, password.value)
    password.value = ''
  } catch (failure) {
    error.value = failure.message
  } finally {
    busy.value = false
  }
}

async function exit() {
  profile.value = false
  try { await logout() } catch (failure) { notify(failure.message) }
}

watch([user, route], ([account, current]) => {
  if (account && account.role !== '管理员' && current === 'accounts') go('home')
})

function fromLesson(target, body) {
  lessonSeed.value = { target, ...body }
  go(target)
}

onMounted(async () => {
  if (!allPages.some(p => p.id === route.value)) go('chat')
  await Promise.all([restoreSession(), health()])
  checking.value = false
})
</script>

<template>
  <div v-if="!user" class="login-screen">
    <section class="login-card panel">
      <span class="brand-mark"><BookOpen :size="23" :stroke-width="1.8"/></span>
      <h1>登录课工坊工作台</h1>
      <p>使用教师或管理员账号登录。</p>
      <form class="login-form" @submit.prevent="enter">
        <label class="field"><span>用户名</span><input v-model.trim="username" autocomplete="username" required></label>
        <label class="field"><span>密码</span><input v-model="password" type="password" autocomplete="current-password" required></label>
        <p v-if="error" class="danger-text" role="alert">{{ error }}</p>
        <button class="button primary" type="submit" :disabled="busy || checking">{{ busy || checking ? '正在连接…' : '登录' }}</button>
      </form>
    </section>
  </div>
  <div v-else class="app-shell">
    <button v-if="menu" class="scrim" aria-label="关闭导航" @click="menu = false"></button>
    <aside class="sidebar" :class="{open: menu}">
      <button class="brand" @click="go('chat')">
        <span class="brand-mark"><BookOpen :size="23" :stroke-width="1.8"/></span>
        <span><strong>课工坊</strong><small>智慧教学平台</small></span>
      </button>
      <nav v-if="teachingArea" class="nav" aria-label="教学导航">
        <div class="nav-caption">教学工作台</div>
        <button v-for="item in teachingNav" :key="item.id" class="nav-item" :class="{active: (page.parent || route) === item.id}" @click="go(item.id)">
          <component :is="item.icon" :size="18"/><span>{{ item.label }}</span>
        </button>
      </nav>
      <nav v-else class="nav" aria-label="教务导航">
        <template v-for="group in groups" :key="group.label">
          <div class="nav-caption">{{ group.label }}</div>
          <button v-for="item in group.pages.filter(p => p.id !== 'accounts' || user?.role === '管理员')" :key="item.id" class="nav-item" :class="{active: route === item.id}" @click="go(item.id)">
            <component :is="item.icon" :size="17"/><span>{{ item.label }}</span>
          </button>
        </template>
      </nav>
      <div class="sidebar-bottom">
        <div v-if="profile" class="account-menu">
          <strong>{{ user.username }}</strong>
          <div v-if="user.classNames" class="assigned-classes">{{ user.classNames }}</div>
          <button @click="exit">退出登录</button>
        </div>
        <button class="profile" @click="profile = !profile" :aria-expanded="profile">
          <span class="avatar">{{ user?.name?.[0] || '课' }}</span>
          <span class="profile-copy"><strong>{{ user?.name || '演示账号' }}</strong><small>{{ user?.role || '本地工作台' }}</small></span>
          <ChevronDown :size="15"/>
        </button>
      </div>
    </aside>

    <main class="main">
      <header class="topbar">
        <div class="top-left"><button class="icon-btn menu-toggle" aria-label="打开导航" @click="menu = !menu"><PanelLeft :size="20"/></button>
          <span class="crumb">{{ teachingArea ? '教学工作台' : '教务管理' }}</span><span class="crumb-divider">/</span><strong>{{ page.label }}</strong>
        </div>
        <div class="top-right">
          <span class="connection" :class="{offline: mode.mode === 'offline'}" :title="mode.model"><component :is="mode.mode === 'offline' ? WifiOff : Wifi" :size="14"/>{{ {demo:'离线演示', model:'模型已连接', offline:'AI 未连接'}[mode.mode] }}</span>
          <button class="button small top-switch" @click="go(teachingArea ? 'home' : 'chat')"><component :is="teachingArea ? School : ArrowLeftRight" :size="16"/>{{ teachingArea ? '教务管理' : '教学工作台' }}</button>
        </div>
      </header>
        <ChatDesk v-if="route === 'chat'" :key="user.id" @navigate="go"/>
        <EssayDesk v-else-if="route === 'essay'" :key="user.id"/>
        <template v-else-if="route === 'slides' || route === 'micro'">
          <nav class="slide-views" aria-label="PPT 生成">
            <button :aria-pressed="route === 'slides'" @click="go('slides')">生成课件</button>
            <button :aria-pressed="route === 'micro'" @click="go('micro')">制作微课</button>
          </nav>
          <KeepAlive :key="user.id">
            <SlideStudio v-if="route === 'slides'" :seed="lessonSeed?.target === 'slides' ? lessonSeed : null" @transfer="fromLesson"/>
            <MicroDesk v-else :seed="lessonSeed?.target === 'micro' ? lessonSeed : null" @consume="lessonSeed = null"/>
          </KeepAlive>
        </template>
        <QuizDesk v-else-if="route === 'quiz'" :key="user.id" :seed="lessonSeed?.target === 'quiz' ? lessonSeed : null"/>
        <LessonDesk v-else-if="route === 'lesson'" :key="user.id" @transfer="fromLesson"/>
        <TaskDesk v-else-if="tasks[route]" :key="route + user.id" :kind="route" :label="page.label" :seed="lessonSeed?.target === route ? lessonSeed : null" @transfer="fromLesson"/>
        <FitnessDesk v-else-if="route === 'fitness'" :key="user.id"/>
        <RecordsDesk v-else-if="collections[route]" :key="route + user.id + routeStatus" :kind="route" :label="page.label" :initial-status="routeStatus"/>
        <EduHome v-else @navigate="go"/>
    </main>
  </div>
  <div v-if="toast" class="toast" role="status"><span>{{ toast }}</span><button class="icon-btn" aria-label="关闭提示" @click="notify('')"><X :size="16"/></button></div>
</template>
