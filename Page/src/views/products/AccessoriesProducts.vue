<template>
  <ProductWorkspace page-title="饰品商品" :tabs="tabs" default-tab="finished" mask-money />
</template>

<script setup>
import ProductWorkspace from './ProductWorkspace.vue'

const tabs = [
  { name: 'finished', label: '手串成品', icon: 'Grid' },
  { name: 'bead', label: '串珠', icon: 'CircleCheck' },
  { name: 'accessory', label: '手串配件', icon: 'Box' },
]
</script>
