# 本地优先与数据节点副本

阿里云保留完整图片原文件和SQLite。N1或其他数据节点在线时，后台复制图片与数据库备份；无节点、节点断线或同步积压均不阻塞业务请求。图片采用多副本，不分片，也不把业务数据库迁往数据节点。

## 运行位置

| 内容 | 阿里云位置 |
| --- | --- |
| 图片原文件 | `/var/lib/wewin/media/products` |
| 图片暂存与回收区 | `media/.tmp`、`media/.trash` |
| 文件清单与每节点任务 | SQLite的`media_object`、`media_replica`表 |
| 节点登记 | `/etc/wewin/media-nodes.json` |
| 节点凭据 | `/etc/wewin/nodes/<节点ID>.json`，仓库外，root:wewin，0640 |
| 同步状态 | `/var/lib/wewin/replication-status.json` |
| 数据库备份 | `/var/backups/wewin` |
| 本地备份状态 | `/var/lib/wewin/backup-local-status.json` |

阿里云已不依赖N1作为在线图片源站。原2GiB缓存卷保留，不作为完整原图存储；不得清理仍被商品引用的本地原图。

## 图片读写与同步

上传先校验格式、大小及SHA-256，再在本地原子发布文件；文件IO在商品数据库事务之外完成。短事务保存商品引用、文件清单和副本任务，成功后用户即可读取。文件以UUID命名，不覆盖旧文件。

Nginx通过原有`/media/products/...`地址读取本地文件，拒绝符号链接。客户端API和图片URL不变。单图上限100MB，写入后至少保留5GiB磁盘空间。容量不足返回503，保留原商品引用；数据节点异常不会导致上传失败。

`wewin-media-replication.service`每30秒检查状态，最多并行2项传输。任务记录租约、重试时间和版本号，程序退出后可重试；失败从5秒退避到5分钟。同名同哈希PUT可以重复执行，节点返回匹配哈希才确认副本。

新节点登记后自动补齐当前图片。节点恢复后先按最新版本处理待同步和删除任务，旧的上传确认不能覆盖新的删除状态。本地缺图时可从节点清单查找并校验后恢复。没有可用副本时保留原引用和缺失状态，不用占位文件伪装恢复成功。

替换和删除使用持久清理记录，再次核对商品引用后才回收。孤儿文件宽限24小时，回收区保留7天且最多5GiB；回收区不是永久历史图片备份。

## 登记数据节点

生产配置示例：

```dotenv
MEDIA_STORAGE_MODE=local
MEDIA_ROOT=/var/lib/wewin/media
MEDIA_MIN_FREE_BYTES=5368709120
MEDIA_NODES_FILE=/etc/wewin/media-nodes.json
MEDIA_REPLICATION_STATUS_FILE=/var/lib/wewin/replication-status.json
MEDIA_CLEANUP_DIR=/var/lib/wewin/media-cleanup
BACKUP_STATUS_FILE=/var/lib/wewin/backup-local-status.json
FILE_UPLOAD_TEMP_DIR=/var/lib/wewin-upload/django
```

无节点时，登记文件使用`{"nodes": []}`。多个节点使用唯一ID和不同的阿里云回环端口，配置格式见`media-nodes.example.json`。节点凭据文件包含`read_token`、`write_token`，与远端Go媒体服务配置一致，至少32字符，禁止提交密钥。

每个节点复用`media-service/`的Go服务和受限反向SSH隧道。N1沿用`127.0.0.1:10080`，新增节点可分配`10082`等独立端口。`deploy/n1/run_media.py`的`tunnel.json`支持`remote_port`，默认10080；同步修改该节点SSH账号的PermitListen限制，保持端口只监听回环地址。保留FRP和其他服务。

阿里云源码提交并同步运行目录后安装后台服务：

```bash
cp deploy/wewin-media-replication.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now wewin-media-replication
journalctl -u wewin-media-replication -n 30 --no-pager
```

一次检查最多处理2项任务，可在阿里云运行目录执行：

```bash
WEWIN_ENV_FILE=/etc/wewin/app.env /opt/wewin-venv/bin/python manage.py run_media_replication --once
```

节点为专用副本目录，不与其他应用共用。配置只允许经SSH转发的回环HTTP地址，不接受业务请求传入节点地址。

## 数据库备份与恢复

每小时通过SQLite在线备份生成本地快照和媒体清单，使用共享屏障，不排斥业务请求，不包含全量图片字节，也不请求远端清单。缺图或哈希未知会写入清单，数据库快照仍能生成。默认保留最近24批，预算512MB；清理过期批次不等待节点确认，保护最近一次有效备份。

数据节点每5分钟用受限SSH拉取、校验并确认仍保留的批次。继续使用`backup_exchange.py pull`；每个节点的导出密钥固定到对应的`serve --status /var/lib/wewin/backup-node-<ID>.json`命令。节点配置中的`backup_ack_file`应与这个确认文件一致。已有N1可沿用旧`backup-status.json`确认文件，但本地备份健康改读`backup-local-status.json`。

安装拉取脚本使用`deploy/n1/install_backup.py`，支持任意具有所需Python环境的数据节点。安装文件包括`backup.py`、`backup_exchange.py`、`restore_backup.py`和`media_files.py`。批次在列出后过期时，客户端重新列出并跳过已清理批次，继续处理最新备份。

```bash
systemctl start wewin-backup
systemctl show wewin-backup -p Result
```

恢复到新目录，不覆盖运行数据：

```bash
python3 deploy/restore_backup.py \
  --archive /path/to/batch.tar.gz \
  --destination /path/to/new-restore \
  --media-root /path/to/local-or-node-media
```

恢复工具检查原文件及回收区。数据库恢复、图片缺失、哈希不符分别报告；只有引用的图片全部恢复且哈希匹配，才标记`media_verified=true`。恢复副本任务会清空旧租约与删除任务，核对文件和引用后由后台服务重建。

## 健康检查

| 路径 | 判断内容 | 节点全部离线时 |
| --- | --- | --- |
| `/health/live/` | 应用进程 | 不受影响 |
| `/health/core/` | 数据库 | 不受影响 |
| `/health/media/` | 本地图片存储 | 本地正常则200 |
| `/health/ready/` | 数据库及本地读写探测 | 本地正常则200 |
| `/health/backup/` | 本地备份新鲜度 | 本地备份正常则200 |
| `/health/replication/` | 节点、任务积压及备份确认 | 已登记节点异常则503，无节点配置则本地模式200 |

同步降级不作为应用就绪条件。健康接口只返回汇总状态，不暴露地址、凭据或商品明细。本地历史缺图单独计数，不阻止新上传与文字业务。

## 切换与回滚

先备份数据库、现有文件、配置和旧清理队列，再暂停旧清理、备份及读写探测任务，安排短停写窗口执行`0020_local_media_replicas`迁移。设置本地模式并安装新版Nginx配置，运行本地探测、同步检查和备份，再恢复应用与调度。

旧清理队列保留，由新版处理器再次核对引用。旧图片原文件能找到时校验后导入本地；无法找到的保留缺失清单。新上传可以先恢复，不等待旧盘修复。

上线后的回滚仍需保留本地原图。新图片尚未复制到远端时，禁止恢复成仅依赖N1的旧模式。运行代码更新必须来自已经提交的阿里云仓库，提交日志与源码合并，部署后核对运行文件和提交号。
