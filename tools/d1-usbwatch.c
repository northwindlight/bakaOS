/*
 * d1-usbwatch — 守护进程：只盯着 WiFi 网卡的 USB 事件
 *
 * 用户给的规格（2026-10-01）：
 *   · 一个守护进程
 *   · 只干一件事：应对 WiFi
 *   · 开机时先枚举 USB
 *   · USB 有事件时再处理一次
 *
 * 具体做的事就两件：
 *   ① 启动时枚举 /sys/bus/usb/devices，看有没有 WiFi 网卡那张卡
 *      （0bda:1a2b = 伪装成 U 盘的 CD 模式；0bda:c811 = 弹出后的真身）
 *      —— 有就跑一次 /usr/sbin/d1-wifi-up，没有就安静待着
 *      （这台板子可以只插有线，那不是错误）
 *   ② 之后监听 netlink uevent，只处理"USB 里是这张卡的 add 事件"
 *      —— 别的 USB 设备、别的子系统，一概不管
 *
 * ★★ 为什么开机那一次必须自己枚举（不能只靠事件）：
 *   内核在启动过程中就枚举完 USB 并把 add 事件发出去了，那时本进程还没
 *   起来；uevent 不缓存、不重放 ⇒ 只听事件必然漏掉开机那一波。
 *
 * ★ 为什么用 PRODUCT 匹配而不是随便什么 USB 事件：
 *   内核给 USB 设备的 uevent 里带着
 *       PRODUCT=<idVendor 十六进制>/<idProduct>/<bcdDevice>
 *   Realtek 这张卡就是 PRODUCT=bda/1a2b/... 或 PRODUCT=bda/c811/...
 *   （0x0bda 用 %x 打出来是 "bda"，无前导零）
 *   —— 所以这里只认这两个前缀，插个 U 盘、插个鼠标都不会触发。
 *
 * ★ 为什么这不是"自己造轮子"：systemd 世界靠 udev 规则干这件事。
 *   这块板子没有 udev，而且内核把 uevent helper 机制也去掉了
 *   （/proc/sys/kernel/hotplug 不存在），busybox mdev 因此当不了
 *   hotplug 助手 ⇒ 在这块板子上，USB 事件确实只能自己听 netlink。
 *
 * 用法: d1-usbwatch [-v]
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <time.h>
#include <poll.h>
#include <dirent.h>
#include <signal.h>
#include <sys/socket.h>
#include <linux/netlink.h>

#define USB_DEV_DIR	"/sys/bus/usb/devices"
#define VID		"0bda"		/* Realtek —— ★sysfs 的 idVendor 是 %04x，带前导零 */
#define PID_CDROM	"1a2b"		/* 伪装成 U 盘的 CD 模式 */
#define PID_WIFI	"c811"		/* 弹出后的真身（RTL8811CU/8821CU） */

/* ★★ 同一个 VID，两处拼写不一样，别混用：
 *      sysfs   /sys/.../idVendor          → %04x  → "0bda"   （wifi_present() 用这个）
 *      uevent  PRODUCT=%x/%x/%x           → %x    → "bda"    （本宏，is_wifi_usb_add() 用）
 *   来源：drivers/usb/core/driver.c: usb_uevent()
 *        add_uevent_var(env, "PRODUCT=%x/%x/%x", idVendor, idProduct, bcdDevice)
 *   2026-09-30 踩过：拿 sysfs 的写法（"0bda"）去比 uevent，热插拔那条路永远
 *   匹配不上；而开机枚举走的是 sysfs，那条路照常工作 ⇒ 故障只在"重新插拔"时
 *   才暴露，两个多月看不出来。 */
#define UEVENT_VID	"bda"
#define PROD_CDROM	"PRODUCT=" UEVENT_VID "/" PID_CDROM "/"	/* PRODUCT=bda/1a2b/100 */
#define PROD_WIFI	"PRODUCT=" UEVENT_VID "/" PID_WIFI "/"	/* PRODUCT=bda/c811/100 */

#define THROTTLE_SECS	8		/* 弹出会连来 2~3 个 add 事件，合并 */
#define UEVENT_BUF	8192

static int verbose;
static volatile sig_atomic_t stop;
static time_t last_run;

static void on_signal(int sig) { (void)sig; stop = 1; }

static void logmsg(const char *fmt, ...)
{
	char line[512];
	va_list ap;
	time_t t = time(NULL);
	struct tm *tm = localtime(&t);
	char ts[32];
	int n, fd;

	strftime(ts, sizeof ts, "%m-%d %H:%M:%S", tm);
	n = snprintf(line, sizeof line, "%s [usbwatch] ", ts);
	va_start(ap, fmt);
	n += vsnprintf(line + n, sizeof line - n, fmt, ap);
	va_end(ap);
	if (n > (int)sizeof line - 2)
		n = (int)sizeof line - 2;
	line[n++] = '\n';

	/* 前台跑时看得到 */
	fwrite(line, 1, n, stderr);
	fflush(stderr);

	/* ★ 作为服务跑时 stdout/stderr 会被 supervise-daemon 吞掉
	 *  （用户记忆里就记着这条教训："另写日志文件"），
	 *   所以自己也往日志文件里写一份，否则出事看不到它自己的判断。 */
	fd = open("/var/log/d1-usb.log",
		  O_WRONLY | O_CREAT | O_APPEND, 0644);
	if (fd >= 0) {
		if (write(fd, line, n) < 0) { /* 写不进去就算了 */ }
		close(fd);
	}
}

/* 起个后台 sh 干活；不阻塞主循环 */
static void run(const char *fmt, ...)
{
	char cmd[512];
	va_list ap;
	pid_t pid;

	va_start(ap, fmt);
	vsnprintf(cmd, sizeof cmd, fmt, ap);
	va_end(ap);

	if (verbose)
		logmsg("run: %s", cmd);

	pid = fork();
	if (pid < 0)
		return;
	if (pid == 0) {
		int fd = open("/dev/null", O_RDONLY);

		if (fd >= 0) { dup2(fd, 0); close(fd); }
		fd = open("/var/log/d1-usb.log",
			  O_WRONLY | O_CREAT | O_APPEND, 0644);
		if (fd >= 0) { dup2(fd, 1); dup2(fd, 2); close(fd); }
		execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
		_exit(127);
	}
}

/* 读 /sys/.../<name>/<file> 里的一行（去掉换行） */
static int read_sys(const char *dev, const char *file, char *out, size_t sz)
{
	char p[256];
	int fd, n;

	snprintf(p, sizeof p, USB_DEV_DIR "/%s/%s", dev, file);
	fd = open(p, O_RDONLY);
	if (fd < 0)
		return -1;
	n = read(fd, out, sz - 1);
	close(fd);
	if (n <= 0)
		return -1;
	out[n] = 0;
	for (int i = 0; i < n; i++)
		if (out[i] == '\n') { out[i] = 0; break; }
	return 0;
}

/* ① 开机枚举：现在插着 WiFi 网卡吗？（CD 模式或真身都算） */
static int wifi_present(void)
{
	DIR *d = opendir(USB_DEV_DIR);
	struct dirent *e;
	int found = 0;

	if (!d)
		return 0;
	while ((e = readdir(d)) != NULL) {
		char vid[16], pid[16];

		if (e->d_name[0] == '.')
			continue;
		if (read_sys(e->d_name, "idVendor", vid, sizeof vid))
			continue;
		if (read_sys(e->d_name, "idProduct", pid, sizeof pid))
			continue;
		if (strcmp(vid, VID))
			continue;
		if (strcmp(pid, PID_CDROM) && strcmp(pid, PID_WIFI))
			continue;
		if (verbose)
			logmsg("枚举到 %s (%s:%s)", e->d_name, vid, pid);
		found = 1;
		break;
	}
	closedir(d);
	return found;
}

/* ② uevent 报文是 NUL 分隔的 "KEY=VALUE"，第一段是 "action@devpath" */
static int is_wifi_usb_add(const char *buf, int len)
{
	const char *p = buf;
	int usb = 0, add = 0, prod = 0;

	while (p < buf + len) {
		size_t n = strnlen(p, len - (p - buf));

		if (n == 0)
			break;
		if (!strcmp(p, "SUBSYSTEM=usb"))
			usb = 1;
		else if (!strcmp(p, "ACTION=add"))
			add = 1;
		else if (!strncmp(p, PROD_CDROM, sizeof PROD_CDROM - 1)
			 || !strncmp(p, PROD_WIFI, sizeof PROD_WIFI - 1))
			prod = 1;
		p += n + 1;
	}
	return usb && add && prod;
}

int main(int argc, char **argv)
{
	struct sockaddr_nl sa;
	char buf[UEVENT_BUF];
	struct pollfd pfd;
	int fd;
	ssize_t n;

	for (int i = 1; i < argc; i++)
		if (strcmp(argv[i], "-v") == 0)
			verbose = 1;

	signal(SIGTERM, on_signal);
	signal(SIGINT, on_signal);
	/* 与 d1-netmon 同样的理由：只 fork 不 wait 的常驻进程必须忽略
	 * SIGCHLD，否则每来一次事件漏一个僵尸，最后顶满 threads-max。 */
	signal(SIGCHLD, SIG_IGN);

	fd = socket(AF_NETLINK, SOCK_DGRAM | SOCK_CLOEXEC,
		    NETLINK_KOBJECT_UEVENT);
	if (fd < 0) {
		logmsg("socket: %s", strerror(errno));
		return 1;
	}
	memset(&sa, 0, sizeof sa);
	sa.nl_family = AF_NETLINK;
	sa.nl_groups = 1;		/* kernel uevent 组 */
	if (bind(fd, (struct sockaddr *)&sa, sizeof sa) < 0) {
		logmsg("bind: %s", strerror(errno));
		return 1;
	}

	logmsg("启动（只管 WiFi 网卡）");

	/* ① 开机先枚举一次 —— 这一波 uevent 早就发完了，事件是补不回来的 */
	if (wifi_present()) {
		logmsg("开机枚举：WiFi 网卡在 -> 拉起 d1-wifi-up");
		last_run = time(NULL);
		run("/usr/sbin/d1-wifi-up");
	} else {
		logmsg("开机枚举：没有 WiFi 网卡（只走有线的话这是正常的）");
	}

	/* ② 之后只听 USB 里这张卡的事件 */
	pfd.fd = fd;
	pfd.events = POLLIN;

	while (!stop) {
		if (poll(&pfd, 1, 60000) <= 0)
			continue;

		n = recv(fd, buf, sizeof buf - 1, 0);
		if (n <= 0)
			continue;
		buf[n] = 0;

		if (!is_wifi_usb_add(buf, (int)n))
			continue;
		if (time(NULL) - last_run < THROTTLE_SECS)
			continue;	/* 同一次插入的后续事件，合并 */
		last_run = time(NULL);

		logmsg("WiFi 网卡 USB 事件 -> 拉起 d1-wifi-up");
		run("/usr/sbin/d1-wifi-up");
	}

	logmsg("退出");
	close(fd);
	return 0;
}
