/*
 * d1-netmon — netlink 事件驱动的网络看护（替代 net-watch.sh 的 5 秒轮询）
 *
 * 为什么要换掉轮询：
 *   net-watch.sh 是 `while true; ...; sleep 5`，每轮 fork 13 个进程
 *   (5×cat + 5×ip + 2×grep + sleep)。A/B 实测净贡献 **2.6 个进程/秒**
 *   —— 约 156 次/分钟、21 万次/天。对单核 1GHz 的板子是纯浪费。
 *
 * 做法：绑 RTMGRP_LINK | RTMGRP_IPV4_IFADDR，poll() 阻塞等内核推事件，
 * 只有真变化时才 fork 去干活（钉 MAC / 跑 udhcpc / 重新关联）。
 * 静止时 CPU 0%、不产生任何进程。
 *
 * 判断状态也用 ioctl(SIOCGIFADDR)/读 sysfs，不再 fork `ip`。
 *
 * 用法: d1-netmon [-v]
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <stdarg.h>
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <fcntl.h>
#include <time.h>
#include <poll.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/ioctl.h>
#include <net/if.h>
#include <netinet/in.h>
#include <linux/netlink.h>
#include <linux/rtnetlink.h>

#define IFACES_MAX	16
#define RETRY_SECS	20	/* wlan0 掉线后多久重试关联 */

static int verbose;
static volatile sig_atomic_t stop;

struct ifstate {
	char name[IFNAMSIZ];
	time_t last_reassoc;
};
static struct ifstate st[IFACES_MAX];

static void on_signal(int sig) { (void)sig; stop = 1; }

static void logmsg(const char *fmt, ...)
{
	va_list ap;
	time_t t = time(NULL);
	struct tm *tm = localtime(&t);
	char ts[32];

	strftime(ts, sizeof ts, "%m-%d %H:%M:%S", tm);
	fprintf(stderr, "%s [netmon] ", ts);
	va_start(ap, fmt);
	vfprintf(stderr, fmt, ap);
	va_end(ap);
	fputc('\n', stderr);
	fflush(stderr);
}

/* 接口若不是 up，就把它拉起来 —— 同步 ioctl，不 fork。
 *
 * ★ 为什么必须有这一步（2026-09-30 血案）：
 *   下面的 carrier() 读 /sys/class/net/X/carrier，而**接口 down 时这个读取
 *   返回 EINVAL**（-1）。原来的逻辑是 `if (c < 0) return;` —— 于是
 *   "down 的接口 → 读不到 carrier → 直接返回 → 永远不会被 up" 成了死锁。
 *
 *   板子上原来有 WiFi，wlan0 由 d1-wifi-up 主动 up，所以这个洞被掩盖了。
 *   用户拔掉 WiFi 网卡后只剩 eth0，而 eth0 开机默认是 down 的：
 *   结果 sshd/dropbear 都在跑，却一个 IP 都没有，SSH 彻底连不上，
 *   只能靠串口救回来（这次就是这么救的）。
 *
 *   up 是幂等的，已 up 时这次 ioctl 不产生任何副作用。 */
static void ensure_up(const char *name)
{
	struct ifreq ifr;
	int s;

	s = socket(AF_INET, SOCK_DGRAM, 0);
	if (s < 0)
		return;
	memset(&ifr, 0, sizeof ifr);
	snprintf(ifr.ifr_name, IFNAMSIZ, "%s", name);
	if (ioctl(s, SIOCGIFFLAGS, &ifr) == 0 && !(ifr.ifr_flags & IFF_UP)) {
		ifr.ifr_flags |= IFF_UP;
		if (ioctl(s, SIOCSIFFLAGS, &ifr) == 0 && verbose)
			logmsg("%s 原本是 down，已拉起", name);
	}
	close(s);
}

/* carrier=1? 读 sysfs，不 fork */
static int carrier(const char *name)
{
	char p[128], b[8];
	int fd, n;

	snprintf(p, sizeof p, "/sys/class/net/%s/carrier", name);
	fd = open(p, O_RDONLY);
	if (fd < 0)
		return -1;
	n = read(fd, b, sizeof b - 1);
	close(fd);
	if (n <= 0)
		return -1;
	b[n] = 0;
	return b[0] == '1';
}

/* 有 IPv4? 用 SIOCGIFADDR，不 fork。
 * 注意别用 /proc/net/fib_trie —— 那张表里只有地址没有接口名。 */
static int has_ipv4(const char *name)
{
	struct ifreq ifr;
	int s, r;

	s = socket(AF_INET, SOCK_DGRAM, 0);
	if (s < 0)
		return -1;
	memset(&ifr, 0, sizeof ifr);
	snprintf(ifr.ifr_name, IFNAMSIZ, "%s", name);
	r = ioctl(s, SIOCGIFADDR, &ifr);
	close(s);
	return r == 0;
}

/* 起个后台 sh 干活；事件驱动，不阻塞主循环 */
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
	if (pid < 0) {
		logmsg("fork 失败: %s", strerror(errno));
		return;
	}
	if (pid == 0) {
		int fd = open("/dev/null", O_RDONLY);

		if (fd >= 0) { dup2(fd, 0); close(fd); }
		fd = open("/var/log/d1-net.log", O_WRONLY | O_CREAT | O_APPEND, 0644);
		if (fd >= 0) { dup2(fd, 1); dup2(fd, 2); close(fd); }
		execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
		_exit(127);
	}
}

/* 遍历现存接口，对每个调 fn（开机扫一遍用） */
static void for_each_iface(void (*fn)(const char *))
{
	FILE *f = fopen("/proc/net/dev", "r");
	char line[256];

	if (!f)
		return;
	while (fgets(line, sizeof line, f)) {
		char *p = line, *q;

		while (*p == ' ')
			p++;
		q = strchr(p, ':');
		if (!q)
			continue;
		*q = 0;
		fn(p);
	}
	fclose(f);
}

static struct ifstate *getstate(const char *name)
{
	for (int i = 0; i < IFACES_MAX; i++)
		if (st[i].name[0] && strcmp(st[i].name, name) == 0)
			return &st[i];
	for (int i = 0; i < IFACES_MAX; i++)
		if (!st[i].name[0]) {
			snprintf(st[i].name, IFNAMSIZ, "%s", name);
			return &st[i];
		}
	return NULL;
}

static void handle_iface(const char *name)
{
	int c, ip;
	struct ifstate *s;

	if (strcmp(name, "lo") == 0 || strncmp(name, "sit", 3) == 0)
		return;

	/* ★ 先确保 up：接口 down 时 carrier 读不出来，会被下面直接 return 掉 */
	ensure_up(name);

	c = carrier(name);
	if (c < 0)
		return;

	if (strcmp(name, "wlan0") == 0) {
		if (c == 0) {
			/* 掉线：节流后重试关联（d1-wifi-up 本身幂等）
			 *
			 * ★ WiFi 的【首次】拉起不归这里 —— 那是 USB 设备事件的事，
			 *   由 d1-usbwatch 负责（用户要求：设备层与接口层解耦）。
			 *   本程序只管"已经关联上的链路掉线了，再拉一次"。 */
			s = getstate(name);
			if (s && time(NULL) - s->last_reassoc >= RETRY_SECS) {
				s->last_reassoc = time(NULL);
				logmsg("wlan0 掉线，%ds 后重跑 d1-wifi-up", RETRY_SECS);
				run("sleep %d; /usr/sbin/d1-wifi-up", RETRY_SECS);
			}
		}
		return;		/* carrier=1 即已关联，地址交给 dhcpcd */
	}

	if (c == 0)
		return;

	/* ★★ 2026-10-01：**本程序不再碰 MAC**（用户定的层次：MAC 只由 u-boot/DT 一个来源给）。
	 *
	 * 曾经那段"钉 MAC"（`ip link set eth0 down/address .../up`）有两个致命副作用，实测都踩到：
	 *   ① 改 MAC 发生在 PHY 还没 link 时，硬件收包过滤编不好 ⇒ 二层单向（发得出收不回）
	 *      ⇒ 网关 ARP 探 4 次无人应、DHCP 无应答 ⇒ dhcpcd 栽进 IPv4LL 死循环；
	 *   ② 它会把 u-boot 固定好的 MAC 又改回去 —— 实测 u-boot 给的是 `62:61:6b:61:6f:73`
	 *      （bakaos），本程序开机的 down/up 立刻把它改成 `02:d1:d1:00:00:01`
	 *      ⇒ 与"MAC 在 u-boot 阶段定死"的方案**互相打架**。
	 *
	 * MAC 现在写死在 u-boot 默认环境里（见记忆 d1-mac-uboot-env：`ethaddr` +
	 * boot0 的 `if (env_get("ethaddr")) continue;` ⇒ 随机生成器整段跳过）。
	 * 本程序只保留用户态该干的那件事：把 down 的接口拉起来（ensure_up）。 */

	ip = has_ipv4(name);

	/* ★ DHCP 不再由本程序负责（2026-09-30 改）。
	 *
	 * 原来这里跑 `udhcpc -n -q ...`，而 busybox 的 -q 是"拿到租约就退出"
	 * —— 全系统没有任何人续约，租约到期被路由器回收后板子拿着废地址永久失联。
	 * 手工补看护/补续约等于在重写一个 DHCP 客户端该做的事，只做了皮毛。
	 *
	 * 现在 DHCP（含租约生命周期、T1 续约、T2 重绑）整体交给 dhcpcd
	 * （/etc/init.d/dhcpcd）。本程序只保留它真正擅长的部分：
	 *   钉 eth0 的 MAC、把 down 的接口拉 up、wlan0 掉线后重跑 d1-wifi-up。
	 * 这两件事 dhcpcd 不管，也不该管。
	 */
	if (ip == 0)
		logmsg("%s 有载波但无地址 —— 等 dhcpcd 处理（本程序不再跑 udhcpc）", name);
}

static void handle_addr(const char *name, int added)
{
	if (added) {
		/* ★★ 2026-10-01：mdnsd 不再自启（已从 default runlevel 摘掉），
		 *    改由本程序在"真有接口拿到 IPv4"时把它拉起来。
		 *
		 *    为什么必须是这里：mDNS 要绑到一个有地址的接口上才有效
		 *    （它的 -i 只接受一个接口）。让它开机自启就得在 start_pre 里
		 *    死等地址（原来是 60 秒），而它又排在 local 前面、local 是
		 *    openrc 标准的 `after *` ⇒ 成环 ⇒ 那 60 秒把 d1-wifi-up 的
		 *    关联和 ttyS0 的 getty 全拖慢（实测控制台 6 分钟才出 login）。
		 *
		 *    现在：mdnsd 完全被动，谁给它地址谁叫它起床。本程序是 netlink
		 *    事件驱动，天然就是那个"谁"。
		 *
		 *    幂等：已经在跑就什么都不做（status 返回 0），所以 DHCP 续约、
		 *    两个网口先后拿到地址，都不会重复启动或抖动。 */
		run("/etc/init.d/mdnsd status >/dev/null 2>&1 || "
		    "/etc/init.d/mdnsd start");

		/* zz-ntp 也从 local 里搬过来：有地址了才校时。
		 * /etc/local.d/zz-ntp.start 现在是个"后台执行 + 先等地址"的小包装。
		 * 用 /tmp/.ntp-done 保证一次开机只跑一遍 —— 两个网口先后拿到地址
		 * 会触发两次本函数，而同步本身要跑几分钟，跑两遍没必要。 */
		run("[ -f /tmp/.ntp-done ] || { /etc/local.d/zz-ntp.start; "
		    "touch /tmp/.ntp-done; }");
		return;
	}
	if (carrier(name) == 1)
		handle_iface(name);
}

int main(int argc, char **argv)
{
	struct sockaddr_nl sa;
	struct nlmsghdr *nh;
	char buf[8192];
	struct pollfd pfd;
	int fd, n;

	for (int i = 1; i < argc; i++)
		if (strcmp(argv[i], "-v") == 0)
			verbose = 1;

	signal(SIGTERM, on_signal);
	signal(SIGINT, on_signal);
	/* ★★ 必须忽略 SIGCHLD（2026-09-29 血的教训，实测踩爆过）
	 *
	 * run() 只 fork 不 wait，而本进程是**常驻守护** —— 不忽略的话
	 * 每个 fork 出的子进程都变成僵尸且永不回收（僵尸也占 task_struct，
	 * 一样吃 threads-max）。
	 *
	 * 实测现场：反复装卸 eth0 驱动会触发大量 netlink 事件，每个事件
	 * fork 一次 ⇒ 僵尸涨到 7911 个，把 threads-max(7913) 顶满 ⇒
	 * 全系统 fork() 失败（bash: fork: Resource temporarily unavailable），
	 * 连 sshd 都起不来新 shell。当时这块板子**没有串口**，差点失联。
	 *
	 * 平时网络稳定时不发作，但每次 wlan0 掉线重连 / eth0 插拔都会
	 * 漏一个僵尸 —— 是个会随运行时间慢慢累积的潜伏 bug。
	 * SIG_IGN 让内核直接回收子进程，从根本上不产生僵尸。 */
	signal(SIGCHLD, SIG_IGN);

	fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_ROUTE);
	if (fd < 0) {
		logmsg("socket: %s", strerror(errno));
		return 1;
	}

	memset(&sa, 0, sizeof sa);
	sa.nl_family = AF_NETLINK;
	sa.nl_groups = RTMGRP_LINK | RTMGRP_IPV4_IFADDR;
	if (bind(fd, (struct sockaddr *)&sa, sizeof sa) < 0) {
		logmsg("bind: %s", strerror(errno));
		return 1;
	}

	logmsg("启动（netlink 事件驱动；DHCP 交给 dhcpcd）");

	/* 开机扫一遍现存接口，别漏掉启动前就已就绪的 */
	for_each_iface(handle_iface);

	pfd.fd = fd;
	pfd.events = POLLIN;

	while (!stop) {
		int r = poll(&pfd, 1, 1000);

		if (r < 0) {
			if (errno == EINTR)
				continue;
			logmsg("poll: %s", strerror(errno));
			break;
		}
		if (r == 0)
			/* 超时只是为了让 SIGTERM 能及时被响应。
			 * DHCP 的续约已交给 dhcpcd，这里不需要任何检查。 */
			continue;

		n = recv(fd, buf, sizeof buf, 0);
		if (n <= 0)
			continue;

		for (nh = (struct nlmsghdr *)buf; NLMSG_OK(nh, (unsigned)n);
		     nh = NLMSG_NEXT(nh, n)) {
			char name[IFNAMSIZ];

			if (nh->nlmsg_type == NLMSG_DONE ||
			    nh->nlmsg_type == NLMSG_ERROR)
				continue;

			switch (nh->nlmsg_type) {
			case RTM_NEWLINK:
			case RTM_DELLINK: {
				struct ifinfomsg *ifi = NLMSG_DATA(nh);

				if (if_indextoname(ifi->ifi_index, name))
					handle_iface(name);
				break;
			}
			case RTM_NEWADDR:
			case RTM_DELADDR: {
				struct ifaddrmsg *ifa = NLMSG_DATA(nh);

				if (if_indextoname(ifa->ifa_index, name))
					handle_addr(name,
						    nh->nlmsg_type == RTM_NEWADDR);
				break;
			}
			default:
				break;
			}
		}
	}

	logmsg("退出");
	close(fd);
	return 0;
}
