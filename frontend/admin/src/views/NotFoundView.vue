<template>
  <div class="not-found">
    <div class="code">404</div>
    <h2>页面不存在</h2>
    <p class="muted">你访问的地址没有对应的管理台页面。</p>
    <el-button type="primary" @click="$router.replace({ name: 'overview' })">返回概览</el-button>
  </div>
</template>

<script setup lang="ts"></script>

<style scoped>
.not-found {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-height: 60vh;
  text-align: center;
}

.code {
  font-size: 72px;
  font-weight: 800;
  letter-spacing: -0.04em;
  background: linear-gradient(135deg, #38bdf8, #2f5bea);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
}

h2 {
  margin: 0;
  font-size: 18px;
}

p {
  margin: 0 0 10px;
}
</style>
