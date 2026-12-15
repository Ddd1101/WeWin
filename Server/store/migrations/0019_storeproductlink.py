from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("store", "0018_alter_finishedproductaccessory_accessory_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="StoreProductLink",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("product_id", models.CharField(max_length=64, verbose_name="1688商品ID")),
                (
                    "product_url",
                    models.CharField(
                        blank=True, max_length=1000, null=True, verbose_name="商品链接"
                    ),
                ),
                (
                    "subject",
                    models.CharField(
                        blank=True, max_length=500, null=True, verbose_name="商品标题"
                    ),
                ),
                (
                    "status",
                    models.CharField(
                        blank=True, max_length=50, null=True, verbose_name="商品状态"
                    ),
                ),
                (
                    "main_image",
                    models.CharField(
                        blank=True, max_length=1000, null=True, verbose_name="主图"
                    ),
                ),
                (
                    "images",
                    models.JSONField(blank=True, default=list, verbose_name="商品图片"),
                ),
                ("sku_count", models.IntegerField(default=0, verbose_name="SKU数量")),
                (
                    "price_info",
                    models.JSONField(blank=True, default=dict, verbose_name="价格与起订信息"),
                ),
                (
                    "raw_data",
                    models.JSONField(blank=True, default=dict, verbose_name="平台原始数据"),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="创建时间")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="更新时间")),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="created_product_links",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="创建人",
                    ),
                ),
                (
                    "store",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="product_links",
                        to="store.store",
                        verbose_name="关联店铺",
                    ),
                ),
            ],
            options={
                "verbose_name": "1688商品链接",
                "verbose_name_plural": "1688商品链接",
                "db_table": "store_product_link",
                "ordering": ["-created_at"],
                "unique_together": {("store", "product_id")},
            },
        ),
    ]
