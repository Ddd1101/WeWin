import json

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from account.models import User, UserType
from store.models import Store, StoreProductLink
from store.services import Ali1688DataPullService
from utils.decorators import jwt_required


def _has_store_permission(user, store):
    """店铺级权限判断，与订单拉取保持一致"""
    if user.user_type in [UserType.SUPER_ADMIN, UserType.SITE_ADMIN]:
        return True
    if user.user_type in [UserType.ENTERPRISE_LEADER, UserType.ENTERPRISE_ADMIN]:
        return user.company == store.company
    if user.user_type == UserType.ENTERPRISE_USER:
        return store.managers.filter(id=user.id).exists()
    return False


def _serialize_product_link(link):
    return {
        'id': link.id,
        'product_id': link.product_id,
        'product_url': link.product_url,
        'subject': link.subject,
        'status': link.status,
        'main_image': link.main_image,
        'images': link.images,
        'sku_count': link.sku_count,
        'price_info': link.price_info,
        'created_at': link.created_at.isoformat(),
        'updated_at': link.updated_at.isoformat(),
    }


def _apply_product_info(link, info):
    link.product_id = info['product_id']
    link.subject = info['subject']
    link.status = info['status']
    link.main_image = info['main_image']
    link.images = info['images']
    link.sku_count = info['sku_count']
    link.price_info = info['price_info']
    link.raw_data = info['raw_data']


def _get_ali_service(store):
    """返回 (service, 错误响应)，仅1688店铺可用"""
    if store.platform != '1688':
        return None, JsonResponse({'error': f'店铺平台 {store.platform} 不支持1688商品管理'}, status=400)
    return Ali1688DataPullService(store), None


def _product_url(product_url, product_id):
    """只保留用户输入的链接；纯ID或空值时生成标准详情链接"""
    if product_url and product_url.startswith('http'):
        return product_url
    return f'https://detail.1688.com/offer/{product_id}.html'


@require_http_methods(['GET'])
@jwt_required
def get_store_product_links(request, store_id):
    try:
        store = Store.objects.get(id=store_id)
        if not _has_store_permission(request.user, store):
            return JsonResponse({'error': '无权限查看商品链接'}, status=403)

        links = StoreProductLink.objects.filter(store=store).order_by('-created_at')
        return JsonResponse({'links': [_serialize_product_link(link) for link in links]})
    except User.DoesNotExist:
        return JsonResponse({'error': '用户不存在'}, status=404)
    except Store.DoesNotExist:
        return JsonResponse({'error': '店铺不存在'}, status=404)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@csrf_exempt
@require_http_methods(['POST'])
@jwt_required
def create_store_product_link(request, store_id):
    try:
        store = Store.objects.get(id=store_id)
        if not _has_store_permission(request.user, store):
            return JsonResponse({'error': '无权限录入商品链接'}, status=403)

        service, error_response = _get_ali_service(store)
        if error_response:
            return error_response

        data = json.loads(request.body or '{}')
        product_url = (data.get('product_url') or '').strip()
        try:
            product_id = Ali1688DataPullService.parse_product_id(product_url)
        except ValueError as e:
            return JsonResponse({'error': str(e)}, status=400)

        info = service.fetch_product(product_id)

        link = StoreProductLink.objects.filter(
            store=store, product_id=info['product_id']
        ).first()
        created = link is None
        if created:
            link = StoreProductLink(store=store, created_by=request.user)

        _apply_product_info(link, info)
        link.product_url = _product_url(product_url, info['product_id'])
        link.save()

        return JsonResponse({
            'link': _serialize_product_link(link),
            'created': created,
            'request_logs': service.request_logs,
        })
    except json.JSONDecodeError:
        return JsonResponse({'error': '无效的请求数据'}, status=400)
    except User.DoesNotExist:
        return JsonResponse({'error': '用户不存在'}, status=404)
    except Store.DoesNotExist:
        return JsonResponse({'error': '店铺不存在'}, status=404)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@csrf_exempt
@require_http_methods(['POST'])
@jwt_required
def refresh_store_product_link(request, store_id, link_id):
    try:
        store = Store.objects.get(id=store_id)
        if not _has_store_permission(request.user, store):
            return JsonResponse({'error': '无权限刷新商品信息'}, status=403)

        service, error_response = _get_ali_service(store)
        if error_response:
            return error_response

        link = StoreProductLink.objects.get(id=link_id, store=store)
        info = service.fetch_product(link.product_id)

        _apply_product_info(link, info)
        link.product_url = _product_url(link.product_url, info['product_id'])
        link.save()

        return JsonResponse({
            'link': _serialize_product_link(link),
            'request_logs': service.request_logs,
        })
    except User.DoesNotExist:
        return JsonResponse({'error': '用户不存在'}, status=404)
    except Store.DoesNotExist:
        return JsonResponse({'error': '店铺不存在'}, status=404)
    except StoreProductLink.DoesNotExist:
        return JsonResponse({'error': '商品链接不存在'}, status=404)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@csrf_exempt
@require_http_methods(['DELETE'])
@jwt_required
def delete_store_product_link(request, store_id, link_id):
    try:
        store = Store.objects.get(id=store_id)
        if not _has_store_permission(request.user, store):
            return JsonResponse({'error': '无权限删除商品链接'}, status=403)

        link = StoreProductLink.objects.get(id=link_id, store=store)
        link.delete()

        return JsonResponse({'success': True})
    except User.DoesNotExist:
        return JsonResponse({'error': '用户不存在'}, status=404)
    except Store.DoesNotExist:
        return JsonResponse({'error': '店铺不存在'}, status=404)
    except StoreProductLink.DoesNotExist:
        return JsonResponse({'error': '商品链接不存在'}, status=404)
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)
