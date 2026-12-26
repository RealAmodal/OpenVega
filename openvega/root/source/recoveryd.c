#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/termios.h>
#include <sys/types.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef CONTROL_SOCKET
#define CONTROL_SOCKET "/tmp/openvega-root.sock"
#endif
#ifndef KEY_FILE
#define KEY_FILE "/var/lib/developer/openvega-recovery.key"
#endif
#ifndef SALT_FILE
#define SALT_FILE "/var/lib/developer/openvega-recovery.salt"
#endif
#ifndef SERIAL_DEVICE
#define SERIAL_DEVICE "/dev/ttyGS0"
#endif
#ifndef PID_FILE
#define PID_FILE "/run/openvega-recoveryd.pid"
#endif
#ifndef RECOVERY_PORT
#define RECOVERY_PORT 58585
#endif
#define MAX_LINE 4096

/* Sessions on the network at once; more wait to be let in. */
#define MAX_SESSIONS 16

struct sha256 {
	uint32_t state[8];
	uint64_t bits;
	uint8_t block[64];
	size_t used;
};

static volatile sig_atomic_t running = 1;

static const uint32_t sha_k[64] = {
	0x428a2f98u,0x71374491u,0xb5c0fbcfu,0xe9b5dba5u,0x3956c25bu,0x59f111f1u,0x923f82a4u,0xab1c5ed5u,
	0xd807aa98u,0x12835b01u,0x243185beu,0x550c7dc3u,0x72be5d74u,0x80deb1feu,0x9bdc06a7u,0xc19bf174u,
	0xe49b69c1u,0xefbe4786u,0x0fc19dc6u,0x240ca1ccu,0x2de92c6fu,0x4a7484aau,0x5cb0a9dcu,0x76f988dau,
	0x983e5152u,0xa831c66du,0xb00327c8u,0xbf597fc7u,0xc6e00bf3u,0xd5a79147u,0x06ca6351u,0x14292967u,
	0x27b70a85u,0x2e1b2138u,0x4d2c6dfcu,0x53380d13u,0x650a7354u,0x766a0abbu,0x81c2c92eu,0x92722c85u,
	0xa2bfe8a1u,0xa81a664bu,0xc24b8b70u,0xc76c51a3u,0xd192e819u,0xd6990624u,0xf40e3585u,0x106aa070u,
	0x19a4c116u,0x1e376c08u,0x2748774cu,0x34b0bcb5u,0x391c0cb3u,0x4ed8aa4au,0x5b9cca4fu,0x682e6ff3u,
	0x748f82eeu,0x78a5636fu,0x84c87814u,0x8cc70208u,0x90befffau,0xa4506cebu,0xbef9a3f7u,0xc67178f2u
};

static uint32_t rotate(uint32_t value, unsigned int count)
{
	return (value >> count) | (value << (32u - count));
}

static void sha256_transform(struct sha256 *context, const uint8_t block[64])
{
	uint32_t words[64];
	uint32_t a,b,c,d,e,f,g,h;
	unsigned int index;
	for (index = 0; index < 16; ++index) {
		words[index] = ((uint32_t)block[index * 4] << 24) |
			((uint32_t)block[index * 4 + 1] << 16) |
			((uint32_t)block[index * 4 + 2] << 8) |
			(uint32_t)block[index * 4 + 3];
	}
	for (; index < 64; ++index) {
		uint32_t s0 = rotate(words[index - 15], 7) ^ rotate(words[index - 15], 18) ^ (words[index - 15] >> 3);
		uint32_t s1 = rotate(words[index - 2], 17) ^ rotate(words[index - 2], 19) ^ (words[index - 2] >> 10);
		words[index] = words[index - 16] + s0 + words[index - 7] + s1;
	}
	a=context->state[0]; b=context->state[1]; c=context->state[2]; d=context->state[3];
	e=context->state[4]; f=context->state[5]; g=context->state[6]; h=context->state[7];
	for (index = 0; index < 64; ++index) {
		uint32_t s1 = rotate(e, 6) ^ rotate(e, 11) ^ rotate(e, 25);
		uint32_t choice = (e & f) ^ ((~e) & g);
		uint32_t first = h + s1 + choice + sha_k[index] + words[index];
		uint32_t s0 = rotate(a, 2) ^ rotate(a, 13) ^ rotate(a, 22);
		uint32_t majority = (a & b) ^ (a & c) ^ (b & c);
		uint32_t second = s0 + majority;
		h=g; g=f; f=e; e=d + first; d=c; c=b; b=a; a=first + second;
	}
	context->state[0]+=a; context->state[1]+=b; context->state[2]+=c; context->state[3]+=d;
	context->state[4]+=e; context->state[5]+=f; context->state[6]+=g; context->state[7]+=h;
}

static void sha256_init(struct sha256 *context)
{
	static const uint32_t initial[8] = {
		0x6a09e667u,0xbb67ae85u,0x3c6ef372u,0xa54ff53au,
		0x510e527fu,0x9b05688cu,0x1f83d9abu,0x5be0cd19u
	};
	memcpy(context->state, initial, sizeof(initial));
	context->bits = 0;
	context->used = 0;
}

static void sha256_update(struct sha256 *context, const void *data, size_t length)
{
	const uint8_t *cursor = data;
	context->bits += (uint64_t)length * 8u;
	while (length) {
		size_t count = sizeof(context->block) - context->used;
		if (count > length)
			count = length;
		memcpy(context->block + context->used, cursor, count);
		context->used += count;
		cursor += count;
		length -= count;
		if (context->used == sizeof(context->block)) {
			sha256_transform(context, context->block);
			context->used = 0;
		}
	}
}

static void sha256_final(struct sha256 *context, uint8_t output[32])
{
	unsigned int index;
	context->block[context->used++] = 0x80;
	if (context->used > 56) {
		memset(context->block + context->used, 0, 64 - context->used);
		sha256_transform(context, context->block);
		context->used = 0;
	}
	memset(context->block + context->used, 0, 56 - context->used);
	for (index = 0; index < 8; ++index)
		context->block[56 + index] = (uint8_t)(context->bits >> (56 - index * 8));
	sha256_transform(context, context->block);
	for (index = 0; index < 8; ++index) {
		output[index * 4] = (uint8_t)(context->state[index] >> 24);
		output[index * 4 + 1] = (uint8_t)(context->state[index] >> 16);
		output[index * 4 + 2] = (uint8_t)(context->state[index] >> 8);
		output[index * 4 + 3] = (uint8_t)context->state[index];
	}
}

static void sha256_once(const void *data, size_t length, uint8_t output[32])
{
	struct sha256 context;
	sha256_init(&context);
	sha256_update(&context, data, length);
	sha256_final(&context, output);
}

static void hmac_sha256(const uint8_t key[32], const void *data, size_t length, uint8_t output[32])
{
	uint8_t inner_pad[64], outer_pad[64], inner[32];
	struct sha256 context;
	unsigned int index;
	for (index = 0; index < 64; ++index) {
		uint8_t value = index < 32 ? key[index] : 0;
		inner_pad[index] = value ^ 0x36;
		outer_pad[index] = value ^ 0x5c;
	}
	sha256_init(&context);
	sha256_update(&context, inner_pad, sizeof(inner_pad));
	sha256_update(&context, data, length);
	sha256_final(&context, inner);
	sha256_init(&context);
	sha256_update(&context, outer_pad, sizeof(outer_pad));
	sha256_update(&context, inner, sizeof(inner));
	sha256_final(&context, output);
}

static int write_all(int fd, const void *data, size_t length)
{
	const uint8_t *cursor = data;
	while (length) {
		ssize_t count = write(fd, cursor, length);
		if (count < 0 && errno == EINTR)
			continue;
		if (count < 0 && errno == EAGAIN) { /* the USB line is full: wait for the PC to take some */
			struct pollfd ready = { .fd = fd, .events = POLLOUT };
			int waited = poll(&ready, 1, 30000);
			if (waited > 0 || (waited < 0 && errno == EINTR))
				continue;
			return -1;
		}
		if (count <= 0)
			return -1;
		cursor += count;
		length -= (size_t)count;
	}
	return 0;
}

static int read_line(int fd, char *line, size_t capacity)
{
	size_t used = 0;
	while (used + 1 < capacity) {
		ssize_t count = read(fd, line + used, 1);
		if (count < 0 && errno == EINTR)
			continue;
		if (count <= 0)
			return -1;
		if (line[used] == '\n') {
			line[used] = '\0';
			if (used && line[used - 1] == '\r')
				line[used - 1] = '\0';
			return 0;
		}
		used++;
	}
	return -1;
}

static int from_hex(const char *text, uint8_t *output, size_t length)
{
	size_t index;
	for (index = 0; index < length; ++index) {
		unsigned int high, low;
		char a = text[index * 2], b = text[index * 2 + 1];
		if (!a || !b)
			return -1;
		high = a >= '0' && a <= '9' ? (unsigned int)(a - '0') :
			a >= 'a' && a <= 'f' ? (unsigned int)(a - 'a' + 10) :
			a >= 'A' && a <= 'F' ? (unsigned int)(a - 'A' + 10) : 16u;
		low = b >= '0' && b <= '9' ? (unsigned int)(b - '0') :
			b >= 'a' && b <= 'f' ? (unsigned int)(b - 'a' + 10) :
			b >= 'A' && b <= 'F' ? (unsigned int)(b - 'A' + 10) : 16u;
		if (high > 15 || low > 15)
			return -1;
		output[index] = (uint8_t)((high << 4) | low);
	}
	return text[length * 2] == '\0' || text[length * 2] == '\n' ? 0 : -1;
}

static void to_hex(const uint8_t *input, size_t length, char *output)
{
	static const char digits[] = "0123456789abcdef";
	size_t index;
	for (index = 0; index < length; ++index) {
		output[index * 2] = digits[input[index] >> 4];
		output[index * 2 + 1] = digits[input[index] & 15];
	}
	output[length * 2] = '\0';
}

static int load_key(uint8_t key[32])
{
	char text[66] = {0};
	int fd = open(KEY_FILE, O_RDONLY | O_CLOEXEC);
	ssize_t count;
	if (fd < 0)
		return errno == ENOENT ? 1 : -1;
	count = read(fd, text, sizeof(text) - 1);
	close(fd);
	if (count < 64)
		return -1;
	text[64] = '\0';
	return from_hex(text, key, 32);
}

static int load_salt(char output[33])
{
	char text[34] = {0};
	int fd = open(SALT_FILE, O_RDONLY | O_CLOEXEC);
	ssize_t count;
	uint8_t decoded[16];
	if (fd < 0) {
		strcpy(output, "-");
		return errno == ENOENT ? 1 : -1;
	}
	count = read(fd, text, sizeof(text) - 1);
	close(fd);
	if (count < 32)
		return -1;
	text[32] = '\0';
	if (from_hex(text, decoded, sizeof(decoded)) < 0)
		return -1;
	memcpy(output, text, 33);
	return 0;
}

static int connect_rootd(void)
{
	struct sockaddr_un address;
	int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -1;
	memset(&address, 0, sizeof(address));
	address.sun_family = AF_UNIX;
	strcpy(address.sun_path, CONTROL_SOCKET);
	if (connect(fd, (struct sockaddr *)&address, sizeof(address)) < 0) {
		close(fd);
		return -1;
	}
	return fd;
}

/* One line from the PC, waited for even on the USB line, which never blocks. Only that line is taken, so anything
   the PC sends after it stays for the next session. */
static int read_command(int fd, char *line, size_t capacity)
{
	size_t used = 0;
	while (used + 2 < capacity) {
		struct pollfd ready = { .fd = fd, .events = POLLIN };
		ssize_t count;
		int waited = poll(&ready, 1, 8000);
		if (waited < 0 && errno == EINTR)
			continue;
		if (waited <= 0)
			return -1;
		count = read(fd, line + used, 1);
		if (count < 0 && (errno == EINTR || errno == EAGAIN))
			continue;
		if (count <= 0)
			return -1;
		if (line[used++] == '\n') {
			line[used] = '\0';
			return 0;
		}
	}
	return -1;
}

static void both_ways(int remote, int local)
{
	char buffer[4096];
	struct pollfd streams[2];
	streams[0].fd = remote; streams[0].events = POLLIN;
	streams[1].fd = local; streams[1].events = POLLIN;
	for (;;) {
		int result = poll(streams, 2, -1);
		int index;
		if (result < 0 && errno == EINTR)
			continue;
		if (result < 0)
			return;
		for (index = 0; index < 2; ++index) {
			if (streams[index].revents & (POLLIN | POLLHUP | POLLERR)) {
				ssize_t count = read(streams[index].fd, buffer, sizeof(buffer));
				if (count < 0 && (errno == EINTR || errno == EAGAIN))
					continue;
				if (count <= 0) {
					shutdown(streams[1 - index].fd, SHUT_WR);
					return;
				}
				if (write_all(streams[1 - index].fd, buffer, (size_t)count) < 0)
					return;
			}
		}
	}
}

/* One session: a command goes to the root program, and its answer comes back until the command ends, however long
   that takes. A root shell (SHELL) is passed both ways. */
static int relay(int remote)
{
	char line[MAX_LINE], buffer[4096];
	int local;
	if (read_command(remote, line, sizeof(line)) < 0)
		return -1;
	local = connect_rootd();
	if (local < 0) {
		(void)write_all(remote, "ERROR root service unavailable\n", 31);
		return -1;
	}
	if (write_all(local, line, strlen(line)) < 0) {
		close(local);
		return -1;
	}
	if (!strncmp(line, "SHELL", 5) && (line[5] == '\n' || line[5] == '\r')) {
		both_ways(remote, local);
	} else {
		for (;;) {
			ssize_t count = read(local, buffer, sizeof(buffer));
			if (count < 0 && errno == EINTR)
				continue;
			if (count <= 0 || write_all(remote, buffer, (size_t)count) < 0)
				break;
		}
	}
	close(local);
	return 0;
}

static int constant_equal(const uint8_t *left, const uint8_t *right, size_t length)
{
	uint8_t difference = 0;
	size_t index;
	for (index = 0; index < length; ++index)
		difference |= left[index] ^ right[index];
	return difference == 0;
}

static int authenticate(
	int client, const uint8_t key[32], const char *key_id, const char *salt
)
{
	uint8_t nonce[32], expected[32], supplied[32];
	char nonce_hex[65], line[128], challenge[160];
	struct timeval timeout = { .tv_sec = 8, .tv_usec = 0 };
	if (getrandom(nonce, sizeof(nonce), 0) != (ssize_t)sizeof(nonce))
		return -1;
	to_hex(nonce, sizeof(nonce), nonce_hex);
	snprintf(
		challenge, sizeof(challenge), "OPENVEGA_AUTH %s %s %s\n",
		nonce_hex, key_id, salt
	);
	if (write_all(client, challenge, strlen(challenge)) < 0)
		return -1;
	(void)setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
	if (read_line(client, line, sizeof(line)) < 0 || strncmp(line, "AUTH ", 5) != 0)
		return -1;
	if (from_hex(line + 5, supplied, sizeof(supplied)) < 0)
		return -1;
	hmac_sha256(key, nonce, sizeof(nonce), expected);
	if (!constant_equal(expected, supplied, sizeof(expected)))
		return -1;
	timeout.tv_sec = 0;
	(void)setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
	return write_all(client, "OPENVEGA_AUTH_OK\n", 17);
}

/* A PC that is switched off or walks away is noticed in about 30 seconds, even while a command is quiet. */
static void keep_alive(int fd)
{
	int on = 1, idle = 15, gap = 5, tries = 3;
	unsigned int limit = 30000;
	(void)setsockopt(fd, SOL_SOCKET, SO_KEEPALIVE, &on, sizeof(on));
	(void)setsockopt(fd, IPPROTO_TCP, TCP_KEEPIDLE, &idle, sizeof(idle));
	(void)setsockopt(fd, IPPROTO_TCP, TCP_KEEPINTVL, &gap, sizeof(gap));
	(void)setsockopt(fd, IPPROTO_TCP, TCP_KEEPCNT, &tries, sizeof(tries));
	(void)setsockopt(fd, IPPROTO_TCP, TCP_USER_TIMEOUT, &limit, sizeof(limit));
}

static int make_tcp_server(void)
{
	struct sockaddr_in address;
	int one = 1;
	int fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -1;
	(void)setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
	memset(&address, 0, sizeof(address));
	address.sin_family = AF_INET;
	address.sin_addr.s_addr = htonl(INADDR_ANY);
	address.sin_port = htons(RECOVERY_PORT);
	if (bind(fd, (struct sockaddr *)&address, sizeof(address)) < 0 || listen(fd, 4) < 0) {
		close(fd);
		return -1;
	}
	return fd;
}

static int make_udp_server(void)
{
	struct sockaddr_in address;
	int one = 1;
	int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -1;
	(void)setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
	memset(&address, 0, sizeof(address));
	address.sin_family = AF_INET;
	address.sin_addr.s_addr = htonl(INADDR_ANY);
	address.sin_port = htons(RECOVERY_PORT);
	if (bind(fd, (struct sockaddr *)&address, sizeof(address)) < 0) {
		close(fd);
		return -1;
	}
	return fd;
}

static int open_serial(void)
{
	struct termios settings;
	int fd = open(SERIAL_DEVICE, O_RDWR | O_NOCTTY | O_CLOEXEC | O_NONBLOCK);
	if (fd < 0)
		return -1;
	if (tcgetattr(fd, &settings) < 0) {
		close(fd);
		return -1;
	}
	cfmakeraw(&settings);
	settings.c_cflag |= CLOCAL | CREAD;
	if (tcsetattr(fd, TCSANOW, &settings) < 0) {
		close(fd);
		return -1;
	}
	return fd;
}

static void stop_handler(int signal_number)
{
	(void)signal_number;
	running = 0;
}

static int self_test(void)
{
	static const uint8_t key[32] = {
		0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,0x0b,
		0x0b,0x0b,0x0b,0x0b,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00,0x00
	};
	static const uint8_t expected[32] = {
		0xb0,0x34,0x4c,0x61,0xd8,0xdb,0x38,0x53,0x5c,0xa8,0xaf,0xce,0xaf,0x0b,0xf1,0x2b,
		0x88,0x1d,0xc2,0x00,0xc9,0x83,0x3d,0xa7,0x26,0xe9,0x37,0x6c,0x2e,0x32,0xcf,0xf7
	};
	uint8_t actual[32];
	/* RFC 4231 test case 1 uses a 20-byte 0x0b key. */
	uint8_t rfc_key[32] = {0};
	memset(rfc_key, 0x0b, 20);
	(void)key;
	hmac_sha256(rfc_key, "Hi There", 8, actual);
	return constant_equal(actual, expected, sizeof(expected)) ? 0 : 1;
}

static int daemonize(void)
{
	pid_t child = fork();
	int nullfd;
	if (child < 0)
		return -1;
	if (child > 0)
		return 1;
	if (setsid() < 0)
		return -1;
	nullfd = open("/dev/null", O_RDWR | O_CLOEXEC);
	if (nullfd >= 0) {
		(void)dup2(nullfd, STDIN_FILENO);
		(void)dup2(nullfd, STDOUT_FILENO);
		(void)dup2(nullfd, STDERR_FILENO);
		if (nullfd > STDERR_FILENO)
			close(nullfd);
	}
	return 0;
}

static void write_pid(void)
{
	char value[32];
	int length = snprintf(value, sizeof(value), "%ld\n", (long)getpid());
	int fd = open(PID_FILE, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
	if (fd >= 0) {
		(void)write_all(fd, value, (size_t)length);
		close(fd);
	}
}

int main(int argc, char **argv)
{
	uint8_t key[32], digest[32];
	char key_id[17] = "";
	char salt[33] = "-";
	int tcp = -1, udp = -1, serial = -1, sessions = 0;
	pid_t serial_session = 0;
	int key_state;
	int detached = argc == 2 && !strcmp(argv[1], "--daemon");
	if (argc == 2 && !strcmp(argv[1], "--self-test"))
		return self_test();
	if (detached) {
		int result = daemonize();
		if (result != 0)
			return result < 0 ? 77 : 0;
	}
	key_state = load_key(key);
	if (key_state < 0)
		return 78;
	if (key_state == 0) {
		if (load_salt(salt) < 0)
			return 81;
		sha256_once(key, sizeof(key), digest);
		to_hex(digest, 8, key_id);
	}
	if (!detached && prctl(PR_SET_PDEATHSIG, SIGTERM) < 0)
		return 79;
	(void)prctl(PR_SET_NAME, "openvega-recoveryd", 0, 0, 0);
	signal(SIGTERM, stop_handler);
	signal(SIGINT, stop_handler);
	signal(SIGPIPE, SIG_IGN);
	write_pid();
	if (key_state == 0) { /* without a password only over USB, or anyone on the network would get root */
		tcp = make_tcp_server();
		udp = make_udp_server();
		if (tcp < 0 || udp < 0)
			return 80;
	}
	/* Each session runs on its own, like sshd and adbd, so a long command never holds up the next one. The USB line
	   carries one session at a time: it is left alone while one runs. */
	while (running) {
		struct pollfd descriptors[3];
		int result;
		pid_t ended;
		while ((ended = waitpid(-1, NULL, WNOHANG)) > 0) {
			if (ended == serial_session)
				serial_session = 0;
			else
				sessions--;
		}
		if (serial < 0)
			serial = open_serial();
		descriptors[0].fd = sessions < MAX_SESSIONS ? tcp : -1; descriptors[0].events = POLLIN;
		descriptors[1].fd = udp; descriptors[1].events = POLLIN;
		descriptors[2].fd = serial_session ? -1 : serial; descriptors[2].events = POLLIN;
		result = poll(descriptors, 3, 1000);
		if (result < 0 && errno == EINTR)
			continue;
		if (result < 0)
			break;
		if (descriptors[0].revents & POLLIN) {
			int client = accept4(tcp, NULL, NULL, SOCK_CLOEXEC);
			if (client >= 0) {
				pid_t session = fork();
				if (session == 0) {
					close(tcp);
					close(udp);
					if (serial >= 0)
						close(serial);
					keep_alive(client);
					if (authenticate(client, key, key_id, salt) == 0)
						(void)relay(client);
					else
						(void)write_all(client, "DENIED\n", 7);
					_exit(0);
				}
				if (session > 0)
					sessions++;
				else
					(void)write_all(client, "ERROR fork\n", 11);
				close(client);
			}
		}
		if (descriptors[1].revents & POLLIN) {
			char request[64], response[96];
			struct sockaddr_in peer;
			socklen_t peer_length = sizeof(peer);
			ssize_t count = recvfrom(udp, request, sizeof(request) - 1, 0,
				(struct sockaddr *)&peer, &peer_length);
			if (count > 0) {
				request[count] = '\0';
				if (!strcmp(request, "OPENVEGA_DISCOVER\n") || !strcmp(request, "OPENVEGA_DISCOVER")) {
					snprintf(response, sizeof(response), "OPENVEGA_RECOVERY %s %u %s\n", key_id, RECOVERY_PORT, salt);
					(void)sendto(udp, response, strlen(response), 0,
						(struct sockaddr *)&peer, peer_length);
				}
			}
		}
		if (serial >= 0 && descriptors[2].revents & POLLIN) {
			pid_t session = fork();
			if (session == 0) {
				if (tcp >= 0)
					close(tcp);
				if (udp >= 0)
					close(udp);
				(void)relay(serial);
				_exit(0);
			}
			if (session > 0)
				serial_session = session;
		} else if (serial >= 0 && descriptors[2].revents & (POLLERR | POLLHUP | POLLNVAL)) {
			close(serial);
			serial = -1;
		}
	}
	if (serial >= 0)
		close(serial);
	if (udp >= 0)
		close(udp);
	if (tcp >= 0)
		close(tcp);
	memset(key, 0, sizeof(key));
	unlink(PID_FILE);
	return 0;
}
