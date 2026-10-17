/*
 * d1-usbms — 从用户态给 USB 设备发 Bulk-Only SCSI 报文
 *            （usb_modeswitch 的最小替代品，只做一件事：把零 CD 网卡弹出去）
 *
 * 为什么需要它：
 *   内核的 usb-storage 对 Realtek 零 CD 网卡（0bda:1a2b）故意打
 *   US_FL_IGNORE_DEVICE（drivers/usb/storage/unusual_devs.h），目的是把设备
 *   留给 usb_modeswitch 去切换成 WiFi 模式。而本 rootfs 是 musl+busybox，
 *   既没有 usb_modeswitch 也没有 libusb，所以这里用裸 usbfs ioctl 发同样的报文。
 *
 *   usb-storage 的 quirks= 参数救不了场：drivers/usb/storage/usb.c 里是先
 *   us->fflags = id->driver_info 再调 usb_stor_adjust_quirks()，后者只会把
 *   用户给的标志 **或** 上去，清不掉 IGNORE_DEVICE。
 *
 * 用法:
 *   d1-usbms <dev> <ep_out_hex> <ep_in_hex> <cdb_hex> [flags_hex] [xferlen_hex]
 *
 * 例（标准 CD 弹出，即 usb_modeswitch 的 StandardEject）:
 *   d1-usbms /dev/bus/usb/004/002 0b 8a 1b0000000200
 *   # CDB = 1B 00 00 00 02 00  = START STOP UNIT，LoEj=1(弹出) Start=0
 *
 * 例（Realtek 专有 ATA PASS-THROUGH 切法，数据阶段为 IN）:
 *   d1-usbms /dev/bus/usb/004/002 0b 8a 850101011801010101010000 80 0c
 *
 * 退出码: 0 报文发出（看 CSW 判定成败）；1 IO 失败；2 参数错
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <sys/ioctl.h>

/* 直接写死，免得不依赖 musl 侧有没有 linux/usbdevice_fs.h */
struct usbdevfs_bulktransfer {
	unsigned int ep;
	unsigned int len;
	unsigned int timeout;	/* 毫秒 */
	void *data;
};
#define USBDEVFS_BULK		_IOWR('U', 2, struct usbdevfs_bulktransfer)
#define USBDEVFS_CLAIMINTERFACE	_IOR('U', 15, unsigned int)
#define USBDEVFS_RELEASEINTERFACE _IOR('U', 16, unsigned int)

static int hex2bin(const char *s, unsigned char *out, int max)
{
	int n = 0;

	if (!s)
		return -1;
	while (s[0] && s[1] && n < max) {
		char b[3] = { s[0], s[1], 0 };
		char *end;
		long v = strtol(b, &end, 16);

		if (*end)
			return -1;
		out[n++] = (unsigned char)v;
		s += 2;
	}
	return n;
}

static int bulk(int fd, unsigned ep, void *data, unsigned len, const char *what)
{
	struct usbdevfs_bulktransfer bt;
	int r;

	memset(&bt, 0, sizeof bt);
	bt.ep = ep;
	bt.len = len;
	bt.timeout = 5000;
	bt.data = data;

	r = ioctl(fd, USBDEVFS_BULK, &bt);
	if (r < 0) {
		fprintf(stderr, "%s 失败: %s\n", what, strerror(errno));
		return -1;
	}
	if ((unsigned)r != len)
		fprintf(stderr, "%s 短传输: %d/%u\n", what, r, len);
	return r;
}

int main(int argc, char **argv)
{
	unsigned ep_out, ep_in, flags = 0, xferlen = 0;
	unsigned char cdb[16], cbw[31], csw[13];
	unsigned int iface = 0;
	int cdblen, fd, i, r;

	if (argc < 5) {
		fprintf(stderr,
			"用法: %s <dev> <ep_out_hex> <ep_in_hex> <cdb_hex> [flags_hex] [xferlen_hex]\n"
			"例:   %s /dev/bus/usb/004/002 0b 8a 1b0000000200\n",
			argv[0], argv[0]);
		return 2;
	}
	ep_out = strtoul(argv[2], NULL, 16);
	ep_in = strtoul(argv[3], NULL, 16);
	cdblen = hex2bin(argv[4], cdb, sizeof cdb);
	if (cdblen <= 0) {
		fprintf(stderr, "CDB 解析失败: %s\n", argv[4]);
		return 2;
	}
	if (argc > 5)
		flags = strtoul(argv[5], NULL, 16);
	if (argc > 6)
		xferlen = strtoul(argv[6], NULL, 16);

	fd = open(argv[1], O_RDWR);
	if (fd < 0) {
		fprintf(stderr, "open %s: %s\n", argv[1], strerror(errno));
		return 1;
	}

	/* 设备当前没有内核驱动（driver=none），正常不会 EBUSY */
	if (ioctl(fd, USBDEVFS_CLAIMINTERFACE, &iface) < 0) {
		fprintf(stderr, "CLAIMINTERFACE 失败: %s"
			"（EBUSY 表示有内核驱动占着，先解绑）\n", strerror(errno));
		close(fd);
		return 1;
	}

	memset(cbw, 0, sizeof cbw);
	cbw[0] = 'U'; cbw[1] = 'S'; cbw[2] = 'B'; cbw[3] = 'C';
	cbw[4] = 0xde; cbw[5] = 0xad; cbw[6] = 0xbe; cbw[7] = 0xef;	/* tag */
	cbw[8]  = xferlen & 0xff;
	cbw[9]  = (xferlen >> 8) & 0xff;
	cbw[10] = (xferlen >> 16) & 0xff;
	cbw[11] = (xferlen >> 24) & 0xff;
	cbw[12] = (unsigned char)flags;	/* 0x00=OUT, 0x80=IN */
	cbw[13] = 0;			/* LUN */
	cbw[14] = (unsigned char)cdblen;
	memcpy(cbw + 15, cdb, cdblen);

	printf("目标 %s  ep_out=0x%02x ep_in=0x%02x flags=0x%02x xferlen=%u\n",
	       argv[1], ep_out, ep_in, flags, xferlen);
	printf("CBW (%d 字节): ", 31);
	for (i = 0; i < 31; i++)
		printf("%02x", cbw[i]);
	printf("\n");

	if (bulk(fd, ep_out, cbw, 31, "CBW 发送") < 0) {
		ioctl(fd, USBDEVFS_RELEASEINTERFACE, &iface);
		close(fd);
		return 1;
	}
	printf("CBW 已发出\n");

	if (xferlen && (flags & 0x80)) {
		unsigned char buf[512];
		unsigned want = xferlen < sizeof buf ? xferlen : sizeof buf;

		r = bulk(fd, ep_in, buf, want, "数据阶段");
		if (r > 0) {
			printf("数据(%d 字节): ", r);
			for (i = 0; i < r && i < 16; i++)
				printf("%02x", buf[i]);
			printf("%s\n", r > 16 ? " ..." : "");
		}
	}

	r = bulk(fd, ep_in, csw, 13, "CSW 读取");
	if (r == 13) {
		printf("CSW: ");
		for (i = 0; i < 13; i++)
			printf("%02x", csw[i]);
		printf("\n");
		if (memcmp(csw, "USBS", 4) != 0)
			printf("警告: CSW 签名不对（不是 'USBS'）\n");
		else
			printf("bCSWStatus = 0x%02x  %s\n", csw[12],
			       csw[12] == 0 ? "成功" :
			       csw[12] == 1 ? "命令失败" : "phase error");
	}

	ioctl(fd, USBDEVFS_RELEASEINTERFACE, &iface);
	close(fd);
	return 0;
}
