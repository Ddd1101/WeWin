<template>
  <ProductWorkspace page-title="童装管理" :tabs="tabs" default-tab="children_clothing" />
</template>

<script setup>
import ProductWorkspace from './ProductWorkspace.vue'

const tabs = [
  { name: 'children_clothing', label: '童装商品', icon: 'ShoppingBag' },
  { name: 'children_clothing_costs', label: '童装成本表', icon: 'Coin' },
]
</script>
