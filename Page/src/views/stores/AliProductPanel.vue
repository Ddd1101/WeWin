<template>
  <div class="ali-product-panel">
    <div class="toolbar">
      <el-input
        v-model="productUrl"
        placeholder="粘贴 1688 商品链接，如 https://detail.1688.com/offer/575779850479.html"
        clearable
        @keyup.enter="handleCreate"
      />
      <el-button type="primary" :loading="creating" @click="handleCreate">添加链接</el-button>
      <el-button :loading="loading" @click="fetchLinks">刷新列表</el-button>
    </div>

    <el-table :data="links" v-loading="loading" row-key="id" style="width: 100%">
      <el-table-column label="主图" width="80">
        <template #default="{ row }">
          <el-image
            v-if="row.main_image"
            :src="row.main_image"
            :preview-src-list="row.images"
            preview-teleported
            fit="cover"
            class="main-image"
          />
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column prop="subject" label="标题" min-width="220" show-overflow-tooltip />
      <el-table-column prop="product_id" label="商品ID" width="140" />
      <el-table-column label="价格" min-width="160">
        <template #default="{ row }">{{ formatPrice(row.price_info) }}</template>
      </el-table-column>
      <el-table-column prop="sku_count" label="SKU" width="70" />
      <el-table-column label="状态" width="110">
        <template #default="{ row }">
          <el-tag size="small" :type="row.status === 'published' ? 'success' : 'info'">
            {{ row.status || '-' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="更新时间" width="170">
        <template #default="{ row }">{{ formatTime(row.updated_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="170" fixed="right">
        <template #default="{ row }">
          <el-button
            link
            type="primary"
            size="small"
            :loading="refreshingId === row.id"
            @click="handleRefresh(row)"
          >
            刷新
          </el-button>
          <el-button link type="success" size="small" @click="openLink(row)">打开</el-button>
          <el-button link type="danger" size="small" @click="handleDelete(row)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup>
import { ref, watch, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getStoreProductLinks,
  createStoreProductLink,
  refreshStoreProductLink,
  deleteStoreProductLink
} from '../../api'

const props = defineProps({
  storeId: {
    type: Number,
    required: true
  }
})

const links = ref([])
const productUrl = ref('')
const loading = ref(false)
const creating = ref(false)
const refreshingId = ref(null)

const formatPrice = (priceInfo) => {
  const ranges = priceInfo?.price_ranges || []
  if (!ranges.length) {
    return '-'
  }
  const unit = priceInfo?.unit || ''
  return ranges
    .map(range => {
      const price = Number(range.price)
      const start = range.startQuantity ? ` ≥${range.startQuantity}` : ''
      return `¥${price.toFixed(2)}${start}${start ? unit : ''}`
    })
    .join(' / ')
}

const formatTime = (value) => {
  if (!value) {
    return '-'
  }
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

const fetchLinks = async () => {
  loading.value = true
  try {
    const response = await getStoreProductLinks(props.storeId)
    links.value = response.data.links
  } catch (error) {
    ElMessage.error(error.response?.data?.error || '获取商品链接失败')
  } finally {
    loading.value = false
  }
}

const handleCreate = async () => {
  if (!productUrl.value.trim()) {
    ElMessage.warning('请先粘贴 1688 商品链接')
    return
  }
  creating.value = true
  try {
    const response = await createStoreProductLink(props.storeId, {
      product_url: productUrl.value.trim()
    })
    ElMessage.success(response.data.created ? '已添加商品链接' : '该商品已存在，已更新商品信息')
    productUrl.value = ''
    await fetchLinks()
  } catch (error) {
    ElMessage.error(error.response?.data?.error || '添加商品链接失败')
  } finally {
    creating.value = false
  }
}

const handleRefresh = async (row) => {
  refreshingId.value = row.id
  try {
    await refreshStoreProductLink(props.storeId, row.id)
    ElMessage.success('商品信息已更新')
    await fetchLinks()
  } catch (error) {
    ElMessage.error(error.response?.data?.error || '刷新商品信息失败')
  } finally {
    refreshingId.value = null
  }
}

const handleDelete = async (row) => {
  try {
    await ElMessageBox.confirm('确定要删除这条商品链接吗？', '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
    await deleteStoreProductLink(props.storeId, row.id)
    ElMessage.success('删除成功')
    await fetchLinks()
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error(error.response?.data?.error || '删除失败')
    }
  }
}

const openLink = (row) => {
  if (row.product_url) {
    window.open(row.product_url, '_blank')
  }
}

watch(() => props.storeId, () => {
  links.value = []
  productUrl.value = ''
  fetchLinks()
})

onMounted(fetchLinks)
</script>

<style scoped>
.ali-product-panel {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.toolbar {
  display: flex;
  gap: 12px;
  align-items: center;
}

.toolbar .el-input {
  max-width: 560px;
}

.main-image {
  width: 48px;
  height: 48px;
  border-radius: 4px;
}
</style>
