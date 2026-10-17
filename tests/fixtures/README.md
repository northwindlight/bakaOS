# UBI 格式样本

`ubi-volume.gz` 由 mtd-utils 的真实 `ubinize` 生成并用 gzip 压缩，是格式回读测试数据，**不是可启动文件系统**。数据卷内容为 `b'bakaOS UBI readback\n' * 100`；包含 rootfs 动态卷、两份卷表、autoresize 标志。

生成参数：`ubinize -m 2048 -p 131072 -s 2048 -Q 20261017`，卷 ID 0，卷名 rootfs。镜像序号与 gzip mtime 固定。样本不含设备数据或凭据。
