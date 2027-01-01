<template>
  <div class="users-container">
    <div class="users-header">
      <h2>用户管理</h2>
      <div class="header-buttons">
        <el-button
          type="success"
          @click="batchActivate"
          :disabled="selectedUsers.length === 0"
        >
          批量激活
        </el-button>
        <el-button
          type="danger"
          @click="batchDeactivate"
          :disabled="selectedUsers.length === 0"
        >
          批量禁用
        </el-button>
        <el-button type="primary" @click="handleRefresh">刷新</el-button>
      </div>
    </div>

    <!-- 筛选条件 -->
    <div class="filter-container">
      <el-form :inline="true" :model="filterForm" class="filter-form">
        <el-form-item label="用户名">
          <el-input
            v-model="filterForm.username"
            placeholder="请输入用户名"
            clearable
          />
        </el-form-item>
        <el-form-item label="姓名">
          <el-input
            v-model="filterForm.realName"
            placeholder="请输入真实姓名"
            clearable
          />
        </el-form-item>
        <el-form-item label="用户类型">
          <el-select
            v-model="filterForm.userType"
            placeholder="请选择用户类型"
            clearable
          >
            <el-option label="网站超级管理员" value="super_admin" />
            <el-option label="网站管理员" value="site_admin" />
            <el-option label="企业负责人" value="enterprise_leader" />
            <el-option label="企业用户管理员" value="enterprise_admin" />
            <el-option label="企业用户普通账户" value="enterprise_user" />
            <el-option label="临时账户" value="temporary" />
          </el-select>
        </el-form-item>
        <el-form-item label="企业">
          <el-input
            v-model="filterForm.company"
            placeholder="请输入企业名称或编号"
            clearable
          />
        </el-form-item>
        <el-form-item label="状态">
          <el-select
            v-model="filterForm.status"
            placeholder="请选择状态"
            clearable
          >
            <el-option label="激活" value="true" />
            <el-option label="禁用" value="false" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="handleFilter">筛选</el-button>
          <el-button @click="resetFilter">重置</el-button>
        </el-form-item>
      </el-form>
    </div>

    <!-- 用户表格 -->
    <el-table
      :data="filteredUsers"
      v-loading="loading"
      stripe
      style="width: 100%"
      :max-height="800"
      @selection-change="handleSelectionChange"
      row-key="id"
    >
      <!-- 展开行 -->
      <el-table-column type="expand">
        <template #default="{ row }">
          <div class="user-details">
            <el-descriptions :column="2" border>
              <el-descriptions-item label="邮箱">{{
                row.email || "未设置"
              }}</el-descriptions-item>
              <el-descriptions-item label="电话">{{
                row.phone || "未设置"
              }}</el-descriptions-item>
              <el-descriptions-item label="企业编号">{{
                row.company_code || "无"
              }}</el-descriptions-item>
              <el-descriptions-item label="创建时间">
                <el-tooltip
                  :content="
                    new Date(row.date_joined).toLocaleString('zh-CN', {
                      year: 'numeric',
                      month: '2-digit',
                      day: '2-digit',
                      hour: '2-digit',
                      minute: '2-digit',
                      second: '2-digit',
                    })
                  "
                  placement="top"
                >
                  <span>{{
                    new Date(row.date_joined).toLocaleString("zh-CN", {
                      year: "numeric",
                      month: "2-digit",
                      day: "2-digit",
                      hour: "2-digit",
                      minute: "2-digit",
                    })
                  }}</span>
                </el-tooltip>
              </el-descriptions-item>
            </el-descriptions>
          </div>
        </template>
      </el-table-column>

      <!-- 表格列 -->
      <el-table-column type="selection" width="55" :selectable="canToggleStatus" />
      <el-table-column prop="id" label="ID" width="80" fixed="left" />
      <el-table-column prop="username" label="用户名" width="150" />
      <el-table-column prop="real_name" label="姓名" width="120">
        <template #default="{ row }">
          {{ row.real_name || "未设置" }}
        </template>
      </el-table-column>
      <el-table-column label="用户类型" width="200">
        <template #default="{ row }">
          <el-select
            v-model="row.user_type"
            @change="(value) => changeUserType({ ...row, user_type: value })"
            size="small"
            style="width: 100%"
            :disabled="!canEditUserType(row)"
          >
            <el-option
              v-for="option in userTypeOptions"
              :key="option.value"
              :label="option.label"
              :value="option.value"
              :disabled="isOptionDisabled(row, option.value)"
            />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column prop="company_name" label="企业名称" min-width="180" />
      <el-table-column label="状态" width="180" fixed="right">
        <template #default="{ row }">
          <el-select
            v-model="row.is_active"
            @change="(value) => toggleUserStatus({ ...row, is_active: value })"
            size="small"
            style="width: 100%"
            :disabled="!canToggleStatus(row)"
          >
            <el-option label="激活" :value="true" />
            <el-option label="禁用" :value="false" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="120" fixed="right">
        <template #default="{ row }">
          <el-button
            size="small"
            type="warning"
            plain
            :disabled="!canResetPassword(row)"
            @click="handleResetPassword(row)"
          >
            重置密码
          </el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup>
import { ref, onMounted, computed } from "vue";
import {
  ElMessage,
  ElMessageBox,
  ElTable,
  ElTableColumn,
  ElButton,
  ElInput,
  ElForm,
  ElFormItem,
  ElSelect,
  ElOption,
  ElDescriptions,
  ElDescriptionsItem,
  ElTooltip,
} from "element-plus";
import { API_BASE_URL } from "../api/config";
import { getCurrentUser, resetUserPassword } from "../api/account";

// 定义用户类型权限等级（数值越小，权限越高）
const USER_TYPE_RANK = {
  super_admin: 0,
  site_admin: 1,
  enterprise_leader: 2,
  enterprise_admin: 3,
  enterprise_user: 4,
  temporary: 5,
};

// 用户类型选项列表
const userTypeOptions = [
  { label: "网站超级管理员", value: "super_admin" },
  { label: "网站管理员", value: "site_admin" },
  { label: "企业负责人", value: "enterprise_leader" },
  { label: "企业用户管理员", value: "enterprise_admin" },
  { label: "企业用户普通账户", value: "enterprise_user" },
  { label: "临时账户", value: "temporary" },
];

// 响应式数据
const users = ref([]);
const loading = ref(false);
const selectedUsers = ref([]);
const currentUser = ref(null);

// 筛选表单
const filterForm = ref({
  username: "",
  realName: "",
  userType: "",
  company: "",
  status: "",
});

// 获取用户类型权限等级（注意 super_admin 的等级是 0，不能用 || 兜底）
const getRank = (userType) => USER_TYPE_RANK[userType] ?? 999;

// 判断某个用户类型选项是否禁用
const isOptionDisabled = (row, optionValue) => {
  if (!currentUser.value) return true;

  const currentRank = getRank(currentUser.value.user_type);
  const targetRank = getRank(row.user_type);
  const newRank = getRank(optionValue);

  // 企业用户普通账户、临时账户无权限变更任何用户的类型（与后端一致）
  if (currentRank >= 4) return true;

  // 如果是自己，禁用
  if (currentUser.value.id === row.id) return true;

  // 如果目标用户权限高于或等于当前用户，禁用
  if (targetRank <= currentRank) return true;

  // 如果目标类型权限高于或等于当前用户，禁用
  if (newRank <= currentRank) return true;

  // 企业用户只能修改自己企业内的用户
  if (
    (currentUser.value.user_type === "enterprise_leader" || 
     currentUser.value.user_type === "enterprise_admin") &&
    row.company_id !== currentUser.value.company_id
  ) {
    return true;
  }

  return false;
};

// 判断是否可以编辑某行的用户类型
const canEditUserType = (row) => {
  if (!currentUser.value) return false;

  const currentRank = getRank(currentUser.value.user_type);
  const targetRank = getRank(row.user_type);

  // 企业用户普通账户、临时账户无权限变更任何用户的类型（与后端一致）
  if (currentRank >= 4) return false;

  // 不能编辑自己
  if (currentUser.value.id === row.id) return false;

  // 不能编辑权限高于或等于自己的用户
  if (targetRank <= currentRank) return false;

  // 企业用户只能编辑自己企业内的用户
  if (
    (currentUser.value.user_type === "enterprise_leader" || 
     currentUser.value.user_type === "enterprise_admin") &&
    row.company_id !== currentUser.value.company_id
  ) {
    return false;
  }

  return true;
};

// 筛选后的用户列表
const filteredUsers = computed(() => {
  return users.value.filter((user) => {
    // 用户名筛选
    if (
      filterForm.value.username &&
      !user.username
        .toLowerCase()
        .includes(filterForm.value.username.toLowerCase())
    ) {
      return false;
    }

    // 真实姓名筛选
    if (filterForm.value.realName) {
      const realNameFilter = filterForm.value.realName.toLowerCase();
      const realName = (user.real_name || "").toLowerCase();
      if (!realName.includes(realNameFilter)) {
        return false;
      }
    }

    // 用户类型筛选
    if (
      filterForm.value.userType &&
      user.user_type !== filterForm.value.userType
    ) {
      return false;
    }

    // 企业筛选
    if (filterForm.value.company) {
      const companyFilter = filterForm.value.company.toLowerCase();
      const companyName = (user.company_name || "").toLowerCase();
      const companyCode = (user.company_code || "").toLowerCase();
      if (
        !companyName.includes(companyFilter) &&
        !companyCode.includes(companyFilter)
      ) {
        return false;
      }
    }

    // 状态筛选
    if (filterForm.value.status && filterForm.value.status !== "") {
      const statusFilter = filterForm.value.status === "true";
      if (user.is_active !== statusFilter) {
        return false;
      }
    }

    return true;
  });
});

// 加载用户列表
const loadUsers = async () => {
  loading.value = true;
  try {
    const token = localStorage.getItem("token");
    const response = await fetch(`${API_BASE_URL}/api/account/users/`, {
      headers: {
        Authorization: `Bearer ${token}`,
      },
    });

    const data = await response.json();

    if (response.ok) {
      users.value = data.users;
    } else {
      ElMessage.error(data.error || "加载用户失败");
    }
  } catch (error) {
    ElMessage.error("加载用户失败，请重试");
  } finally {
    loading.value = false;
  }
};

// 刷新用户列表
const handleRefresh = () => {
  loadUsers();
};

// 处理筛选
const handleFilter = () => {
  // 筛选逻辑由computed属性处理
};

// 重置筛选
const resetFilter = () => {
  filterForm.value = {
    username: "",
    realName: "",
    userType: "",
    company: "",
    status: "",
  };
};

// 变更用户类型
const changeUserType = async (user) => {
  try {
    // 从原始用户列表中获取当前用户的原始类型
    const originalUser = users.value.find((u) => u.id === user.id);
    const originalUserType = originalUser
      ? originalUser.user_type
      : user.user_type;
    const newUserType = user.user_type;

    const token = localStorage.getItem("token");
    const response = await fetch(
      `${API_BASE_URL}/api/account/users/${user.id}/update-type/`,
      {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ user_type: newUserType }),
      },
    );

    const data = await response.json();

    if (response.ok) {
      ElMessage.success("用户类型变更成功");
      loadUsers();
    } else {
      ElMessage.error(data.error || "变更失败");
      // 恢复原来的用户类型
      const userIndex = users.value.findIndex((u) => u.id === user.id);
      if (userIndex !== -1) {
        users.value[userIndex].user_type = originalUserType;
      }
    }
  } catch (error) {
    ElMessage.error("变更失败，请重试");
    // 重新加载用户列表以确保数据一致性
    loadUsers();
  }
};

// 切换用户状态
const toggleUserStatus = async (user) => {
  try {
    // 从原始用户列表中获取当前用户的原始状态
    const originalUser = users.value.find((u) => u.id === user.id);
    const originalStatus = originalUser
      ? originalUser.is_active
      : user.is_active;
    const newStatus = user.is_active;

    const token = localStorage.getItem("token");
    const response = await fetch(
      `${API_BASE_URL}/api/account/users/${user.id}/status/`,
      {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ is_active: newStatus }),
      },
    );

    const data = await response.json();

    if (response.ok) {
      ElMessage.success(`${newStatus ? "激活" : "禁用"}成功`);
      loadUsers();
    } else {
      ElMessage.error(data.error || "操作失败");
      // 恢复原来的状态
      const userIndex = users.value.findIndex((u) => u.id === user.id);
      if (userIndex !== -1) {
        users.value[userIndex].is_active = originalStatus;
      }
    }
  } catch (error) {
    ElMessage.error("操作失败，请重试");
    // 重新加载用户列表以确保数据一致性
    loadUsers();
  }
};

// 判断是否可以切换某用户的启用状态（与后端 update_user_status 权限保持一致）
const canToggleStatus = (row) => {
  if (!currentUser.value) return false;

  // 企业已被禁用时不允许激活该用户
  if (
    row.company_is_active !== undefined &&
    row.company_is_active !== null &&
    !row.company_is_active
  ) {
    return false;
  }

  const type = currentUser.value.user_type;
  if (type === "super_admin" || type === "site_admin") {
    return row.user_type !== "super_admin";
  }
  if (type === "enterprise_leader") {
    return (
      row.company_id === currentUser.value.company_id &&
      row.user_type !== "super_admin"
    );
  }
  if (type === "enterprise_admin") {
    return (
      row.company_id === currentUser.value.company_id &&
      row.user_type === "enterprise_user"
    );
  }
  return false;
};

// 判断是否可以重置某用户的密码
const canResetPassword = (row) => {
  if (!currentUser.value) return false;
  const type = currentUser.value.user_type;
  // 仅 super_admin 与 site_admin 可重置他人密码，且不能重置自己
  if (type !== "super_admin" && type !== "site_admin") return false;
  if (currentUser.value.id === row.id) return false;
  // site_admin 不能重置 super_admin
  if (type === "site_admin" && row.user_type === "super_admin") return false;
  return true;
};

// 重置用户密码
const handleResetPassword = async (row) => {
  try {
    const { value } = await ElMessageBox.prompt(
      `请输入用户「${row.username}」的新密码`,
      "重置密码",
      {
        confirmButtonText: "确定",
        cancelButtonText: "取消",
        inputType: "password",
        inputPattern: /^.{6,}$/,
        inputErrorMessage: "密码长度至少 6 位",
      },
    );
    await resetUserPassword(row.id, { new_password: value });
    ElMessage.success("密码重置成功");
  } catch (error) {
    if (error !== "cancel" && error !== "close") {
      ElMessage.error(error?.response?.data?.error || "重置失败");
    }
  }
};

// 处理选择变更
const handleSelectionChange = (selection) => {
  selectedUsers.value = selection;
};

// 批量操作的公共函数
const batchUpdateUsers = async (isActive, actionText) => {
  try {
    const token = localStorage.getItem("token");

    // 过滤掉超级管理员
    const usersToUpdate = selectedUsers.value.filter(
      (u) => u.user_type !== "super_admin",
    );

    if (usersToUpdate.length === 0) {
      ElMessage.warning(
        `没有可${actionText}的用户（超级管理员不能被批量操作）`,
      );
      return;
    }

    await ElMessageBox.confirm(
      `确定要批量${actionText}选中的 ${usersToUpdate.length} 个用户吗？`,
      "提示",
      {
        confirmButtonText: "确定",
        cancelButtonText: "取消",
        type: "warning",
      },
    );

    const promises = usersToUpdate.map((user) =>
      fetch(`${API_BASE_URL}/api/account/users/${user.id}/status/`, {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ is_active: isActive }),
      }).then((response) => response.ok),
    );

    const results = await Promise.all(promises);
    const successCount = results.filter((r) => r).length;
    const failCount = results.length - successCount;

    if (successCount > 0) {
      ElMessage.success(
        `批量${actionText}成功 ${successCount} 个用户${failCount > 0 ? `，${failCount} 个用户${actionText}失败` : ""}`,
      );
    }
    if (failCount > 0 && successCount === 0) {
      ElMessage.error(`批量${actionText}失败`);
    }

    loadUsers();
    selectedUsers.value = [];
  } catch (error) {
    console.error("批量操作错误:", error);
    if (error !== "cancel") {
      ElMessage.error(`批量${actionText}失败，请重试`);
    }
  }
};

// 批量激活
const batchActivate = () => {
  batchUpdateUsers(true, "激活");
};

// 批量禁用
const batchDeactivate = () => {
  batchUpdateUsers(false, "禁用");
};

// 加载当前用户信息
const loadCurrentUser = async () => {
  try {
    const response = await getCurrentUser();
    currentUser.value = response.data;
  } catch (error) {
    console.error("加载当前用户信息失败", error);
  }
};

// 页面挂载时加载用户列表
onMounted(() => {
  loadCurrentUser();
  loadUsers();
});
</script>

<style scoped>
.users-container {
  padding: 20px;
  background-color: #f5f7fa;
  min-height: 100vh;
}

.users-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20px;
  padding: 20px;
  background-color: #fff;
  border-radius: 8px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
}

.users-header h2 {
  margin: 0;
  color: #333;
  font-size: 20px;
  font-weight: 600;
}

.header-buttons {
  display: flex;
  gap: 10px;
}

.filter-container {
  margin-bottom: 20px;
  padding: 20px;
  background-color: #fff;
  border-radius: 8px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.1);
}

.filter-form {
  width: 100%;
  display: flex;
  flex-wrap: wrap;
  gap: 15px;
}

.filter-form .el-form-item {
  margin-right: 0;
  margin-bottom: 10px;
  flex: 1 1 200px;
}

.filter-form .el-input,
.filter-form .el-select {
  width: 100%;
}

.filter-form .el-button {
  margin-top: 25px;
  flex: 0 0 auto;
}

@media (max-width: 768px) {
  .filter-form .el-form-item {
    flex: 1 1 100%;
  }

  .filter-form .el-button {
    margin-top: 10px;
  }
}

.user-details {
  padding: 10px 0;
}

.el-table {
  background-color: #fff;
  border-radius: 4px;
  box-shadow: 0 2px 4px rgba(0, 0, 0, 0.1);
}

.el-table__expanded-cell {
  background-color: #f9fafc !important;
}
</style>
