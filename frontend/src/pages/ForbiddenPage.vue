<script setup lang="ts">
import { RouterLink } from 'vue-router'
</script>

<template>
  <div class="page message-page">
    <p class="message-code">403</p>
    <h1>没有访问权限</h1>
    <p class="description">
      当前账号没有访问该页面的权限。管理员页面仅对系统管理员开放；课程内容仅对课程成员开放。
    </p>
    <div class="message-actions">
      <RouterLink class="btn btn-primary" to="/courses">返回我的课程</RouterLink>
      <RouterLink class="btn btn-secondary" to="/status">查看系统状态</RouterLink>
    </div>
  </div>
</template>
