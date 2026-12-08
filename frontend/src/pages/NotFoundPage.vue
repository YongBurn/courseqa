<script setup lang="ts">
import { RouterLink, useRoute } from 'vue-router'

const route = useRoute()
</script>

<template>
  <div class="page message-page">
    <p class="message-code">404</p>
    <h1>页面不存在</h1>
    <p class="description">
      没有找到地址为 <code>{{ route.fullPath }}</code> 的页面。它可能已被移动，或链接输入有误。
    </p>
    <div class="message-actions">
      <RouterLink class="btn btn-primary" to="/courses">返回我的课程</RouterLink>
      <RouterLink class="btn btn-secondary" to="/status">查看系统状态</RouterLink>
    </div>
  </div>
</template>
