import { createRouter, createWebHistory } from "vue-router";

const routes = [
  {
    path: "/login",
    name: "Login",
    component: () => import("../views/Login.vue"),
  },
  {
    path: "/register",
    name: "Register",
    component: () => import("../views/Register.vue"),
  },
  {
    path: "/bind-company",
    name: "BindCompany",
    component: () => import("../views/BindCompany.vue"),
  },
  {
    path: "/",
    name: "Layout",
    component: () => import("../layout/index.vue"),
    redirect: "/dashboard",
    children: [
      {
        path: "dashboard",
        name: "Dashboard",
        component: () => import("../views/Dashboard.vue"),
        meta: { title: "数据概览", icon: "DataAnalysis" },
      },
      {
        path: "customers",
        name: "Customers",
        meta: { title: "客户管理", icon: "User" },
        redirect: "/customers/list",
        children: [
          {
            path: "list",
            name: "CustomerList",
            component: () => import("../views/Customers.vue"),
            meta: { title: "客户列表", icon: "List" },
          },
          {
            path: ":id/products",
            name: "CustomerProducts",
            component: () => import("../views/CustomerProducts.vue"),
            meta: { title: "客户商品管理", icon: "Goods", hidden: true },
          },
        ],
      },
      {
        path: "stores",
        name: "Stores",
        meta: { title: "店铺管理", icon: "Shop" },
        redirect: "/stores/list",
        children: [
          {
            path: "list",
            name: "StoreList",
            component: () => import("../views/Stores.vue"),
            meta: { title: "店铺列表", icon: "List" },
          },
          {
            path: "test",
            name: "StoreTest",
            component: () => import("../views/stores/StoreTest.vue"),
            meta: { title: "订单总览", icon: "Document" },
          },
        ],
      },
      {
        path: "products",
        name: "Products",
        meta: { title: "商品管理", icon: "Goods" },
        redirect: "/products/accessories",
        children: [
          {
            path: "accessories",
            name: "AccessoryProducts",
            component: () => import("../views/products/AccessoriesProducts.vue"),
            meta: { title: "饰品商品", icon: "Goods" },
          },
          {
            path: "children",
            name: "ChildrenProducts",
            component: () => import("../views/products/ChildrenProducts.vue"),
            meta: { title: "童装管理", icon: "ShoppingBag" },
          },
        ],
      },
      {
        path: "children-clothing-costs",
        redirect: {
          path: "/products/children",
          query: { tab: "children_clothing_costs" },
        },
        meta: { hidden: true },
      },
      {
        path: "inventory",
        name: "Inventory",
        component: () => import("../views/Inventory.vue"),
        meta: { title: "库存管理", icon: "Box" },
      },
      {
        path: "sales",
        name: "Sales",
        component: () => import("../views/Sales.vue"),
        meta: { title: "销售数据", icon: "TrendCharts" },
      },
      {
        path: "users",
        name: "Users",
        component: () => import("../views/Users.vue"),
        meta: { title: "用户管理", icon: "User" },
      },
      {
        path: "profile",
        name: "Profile",
        component: () => import("../views/Profile.vue"),
        meta: { title: "个人信息", icon: "UserFilled" },
      },
      {
        path: "companies",
        name: "Companies",
        component: () => import("../views/Companies.vue"),
        meta: {
          title: "企业管理",
          icon: "OfficeBuilding",
          requiresAdmin: true,
        },
      },
    ],
  },
];

const router = createRouter({
  history: createWebHistory(),
  routes,
});

router.beforeEach((to, from, next) => {
  const token = localStorage.getItem("token");
  if (
    to.path !== "/login" &&
    to.path !== "/register" &&
    to.path !== "/bind-company" &&
    !token
  ) {
    next("/login");
  } else if ((to.path === "/login" || to.path === "/register") && token) {
    next("/");
  } else {
    // 校验 requiresAdmin 路由权限
    const requiresAdmin = to.matched.some(
      (record) => record.meta && record.meta.requiresAdmin
    );
    if (requiresAdmin) {
      try {
        const userInfo = JSON.parse(localStorage.getItem("userInfo") || "{}");
        const userType = userInfo.user_type;
        if (userType !== "super_admin" && userType !== "site_admin") {
          next("/dashboard");
          return;
        }
      } catch (e) {
        next("/dashboard");
        return;
      }
    }
    next();
  }
});

export default router;
