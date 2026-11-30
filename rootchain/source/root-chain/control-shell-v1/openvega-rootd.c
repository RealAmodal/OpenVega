#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#ifndef PROOF_DIR
#define PROOF_DIR "/run/openvega-root-proof"
#endif
#define PROOF_FILE PROOF_DIR "/session.txt"
#define READY_FILE PROOF_DIR "/ready"
#ifndef CONTROL_SOCKET
#define CONTROL_SOCKET "/run/devmode/openvega-root.sock"
#endif
#define OTA_POLICY "/var/lib/developer/openvega-ota.sh"
#define PROTECTION_POLICY "/var/lib/developer/openvega-protection.sh"
#define NETWORK_POLICY "/var/lib/developer/openvega-network.sh"
#define RECOVERY_POLICY "/var/lib/developer/openvega-recovery-usb.sh"
#define RECOVERY_DAEMON "/var/lib/servicergrd/openvega-recoveryd"
#define RECOVERY_INSTALL_BOOT "/var/lib/developer/openvega-recovery/installed-boot-id"

static char proof[8192];
static size_t proof_len;

static ssize_t read_small(const char *path, char *buffer, size_t capacity);

static int write_all(int fd, const void *buffer, size_t length)
{
	const char *cursor = buffer;
	while (length) {
		ssize_t written = write(fd, cursor, length);
		if (written < 0) {
			if (errno == EINTR)
				continue;
			return -1;
		}
		cursor += written;
		length -= (size_t)written;
	}
	return 0;
}

static int run_policy(const char *path, const char *action)
{
	pid_t child;
	int status = 0;

	if (access(path, X_OK) < 0)
		return -1;
	child = fork();
	if (child < 0)
		return -1;
	if (child == 0) {
		execl(path, path, action, (char *)NULL);
		_exit(127);
	}
	while (waitpid(child, &status, 0) < 0 && errno == EINTR)
		;
	return WIFEXITED(status) && WEXITSTATUS(status) == 0 ? 0 : -1;
}

static int recovery_ready_for_this_boot(void)
{
	char installed_boot[128] = {0};
	char current_boot[128] = {0};
	if (access(RECOVERY_DAEMON, X_OK) < 0 || access(RECOVERY_POLICY, X_OK) < 0)
		return 0;
	if (read_small(RECOVERY_INSTALL_BOOT, installed_boot, sizeof(installed_boot)) < 0)
		return 0;
	if (read_small("/proc/sys/kernel/random/boot_id", current_boot, sizeof(current_boot)) < 0)
		return 0;
	installed_boot[strcspn(installed_boot, "\r\n")] = '\0';
	current_boot[strcspn(current_boot, "\r\n")] = '\0';
	return installed_boot[0] && strcmp(installed_boot, current_boot) != 0;
}

static pid_t start_recovery_supervisor(int inherited_server)
{
	pid_t supervisor = fork();
	if (supervisor != 0)
		return supervisor;
	close(inherited_server);
	(void)prctl(PR_SET_PDEATHSIG, SIGTERM);
	if (getppid() == 1)
		_exit(0);
	for (;;) {
		pid_t child;
		int status;
		if (!recovery_ready_for_this_boot()) {
			sleep(2);
			continue;
		}
		if (run_policy(RECOVERY_POLICY, "boot") < 0) {
			sleep(2);
			continue;
		}
		child = fork();
		if (child == 0) {
			execl(RECOVERY_DAEMON, RECOVERY_DAEMON, (char *)NULL);
			_exit(127);
		}
		if (child < 0) {
			sleep(2);
			continue;
		}
		while (waitpid(child, &status, 0) < 0 && errno == EINTR)
			;
		sleep(2);
	}
}

static void apply_boot_policy(void)
{
	if (run_policy(OTA_POLICY, "boot") < 0)
		return;
	if (run_policy(PROTECTION_POLICY, "boot") < 0)
		return;
	(void)run_policy(NETWORK_POLICY, "boot");
}

static ssize_t read_small(const char *path, char *buffer, size_t capacity)
{
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	ssize_t total = 0;
	if (fd < 0)
		return -1;
	while ((size_t)total + 1 < capacity) {
		ssize_t count = read(fd, buffer + total, capacity - (size_t)total - 1);
		if (count < 0 && errno == EINTR)
			continue;
		if (count <= 0)
			break;
		total += count;
	}
	close(fd);
	buffer[total < 0 ? 0 : total] = '\0';
	return total;
}

static void append_text(const char *label, const char *value)
{
	int count;
	if (proof_len >= sizeof(proof))
		return;
	count = snprintf(proof + proof_len, sizeof(proof) - proof_len,
			 "%s=%s\n", label, value);
	if (count > 0 && (size_t)count < sizeof(proof) - proof_len)
		proof_len += (size_t)count;
}

static int collect_proof(void)
{
	char status[4096] = "unavailable";
	char smack[256] = "unavailable";
	char boot[128] = "unavailable";
	char scalar[256];
	struct timespec now = {0};
	proof_len = 0;
	(void)read_small("/proc/self/status", status, sizeof(status));
	(void)read_small("/proc/self/attr/current", smack, sizeof(smack));
	(void)read_small("/proc/sys/kernel/random/boot_id", boot, sizeof(boot));
	for (char *p = smack; *p; ++p)
		if (*p == '\n' || *p == '\r')
			*p = '\0';
	for (char *p = boot; *p; ++p)
		if (*p == '\n' || *p == '\r')
			*p = '\0';
	(void)clock_gettime(CLOCK_MONOTONIC, &now);
	snprintf(scalar, sizeof(scalar), "%ld.%09ld-%ld", (long)now.tv_sec,
		 (long)now.tv_nsec, (long)getpid());
	append_text("schema", "openvega-root-session-v1");
	append_text("session", scalar);
	snprintf(scalar, sizeof(scalar), "%ld", (long)getpid());
	append_text("pid", scalar);
	snprintf(scalar, sizeof(scalar), "%ld", (long)getppid());
	append_text("ppid", scalar);
	snprintf(scalar, sizeof(scalar), "%ld", (long)getuid());
	append_text("uid", scalar);
	snprintf(scalar, sizeof(scalar), "%ld", (long)geteuid());
	append_text("euid", scalar);
	snprintf(scalar, sizeof(scalar), "%ld", (long)getgid());
	append_text("gid", scalar);
	snprintf(scalar, sizeof(scalar), "%ld", (long)getegid());
	append_text("egid", scalar);
	append_text("smack", smack);
	append_text("boot_id", boot);
	append_text("control", "PING,STATUS,REFRESH,EXEC,SHELL,STOP");
	if (proof_len + 9 + strlen(status) < sizeof(proof)) {
		memcpy(proof + proof_len, "status:\n", 8);
		proof_len += 8;
		memcpy(proof + proof_len, status, strlen(status));
		proof_len += strlen(status);
		if (proof_len && proof[proof_len - 1] != '\n')
			proof[proof_len++] = '\n';
	}
	return 0;
}

static int publish_proof(void)
{
	int fd;
	(void)chmod(PROOF_DIR, 0700);
	if (mkdir(PROOF_DIR, 0700) < 0 && errno != EEXIST)
		return -1;
	if (chmod(PROOF_DIR, 0700) < 0)
		return -1;
	(void)chmod(PROOF_FILE, 0600);
	(void)chmod(READY_FILE, 0600);
	fd = open(PROOF_FILE, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
	if (fd < 0)
		return -1;
	if (write_all(fd, proof, proof_len) < 0 || fsync(fd) < 0) {
		close(fd);
		return -1;
	}
	close(fd);
	if (chmod(PROOF_FILE, 0444) < 0)
		return -1;
	fd = open(READY_FILE, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0444);
	if (fd < 0)
		return -1;
	if (write_all(fd, "root-session-ready\n", 19) < 0) {
		close(fd);
		return -1;
	}
	close(fd);
	if (chmod(READY_FILE, 0444) < 0 || chmod(PROOF_DIR, 0555) < 0)
		return -1;
	return 0;
}

static int authorized_peer(int fd)
{
	struct ucred peer;
	socklen_t length = sizeof(peer);
	if (getsockopt(fd, SOL_SOCKET, SO_PEERCRED, &peer, &length) < 0)
		return 0;
	return peer.uid == 0 || peer.uid == 5000
#ifdef OPENVEGA_TEST_PEER_UID
		|| peer.uid == OPENVEGA_TEST_PEER_UID
#endif
		;
}

static int make_server(void)
{
	struct sockaddr_un address;
	int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
	if (fd < 0)
		return -1;
	memset(&address, 0, sizeof(address));
	address.sun_family = AF_UNIX;
	if (strlen(CONTROL_SOCKET) >= sizeof(address.sun_path)) {
		close(fd);
		errno = ENAMETOOLONG;
		return -1;
	}
	strcpy(address.sun_path, CONTROL_SOCKET);
	unlink(CONTROL_SOCKET);
	if (bind(fd, (struct sockaddr *)&address, sizeof(address)) < 0 ||
	    chmod(CONTROL_SOCKET, 0666) < 0 || listen(fd, 4) < 0) {
		close(fd);
		unlink(CONTROL_SOCKET);
		return -1;
	}
	return fd;
}

static void write_status(int client, int status)
{
	char trailer[64];
	if (WIFEXITED(status))
		snprintf(trailer, sizeof(trailer), "\nOPENVEGA_EXIT=%d\n", WEXITSTATUS(status));
	else if (WIFSIGNALED(status))
		snprintf(trailer, sizeof(trailer), "\nOPENVEGA_SIGNAL=%d\n", WTERMSIG(status));
	else
		snprintf(trailer, sizeof(trailer), "\nOPENVEGA_STATUS=unknown\n");
	(void)write_all(client, trailer, strlen(trailer));
}

static void execute_command(int client, const char *script)
{
	char buffer[4096];
	int output[2];
	int status = 0;
	pid_t child;

	if (!script[0]) {
		(void)write_all(client, "ERROR empty command\n", 20);
		return;
	}
	if (pipe2(output, O_CLOEXEC) < 0) {
		(void)write_all(client, "ERROR pipe\n", 11);
		return;
	}
	child = fork();
	if (child < 0) {
		close(output[0]);
		close(output[1]);
		(void)write_all(client, "ERROR fork\n", 11);
		return;
	}
	if (child == 0) {
		int nullfd = open("/dev/null", O_RDONLY | O_CLOEXEC);
		if (nullfd >= 0) {
			(void)dup2(nullfd, STDIN_FILENO);
			close(nullfd);
		}
		(void)dup2(output[1], STDOUT_FILENO);
		(void)dup2(output[1], STDERR_FILENO);
		close(output[0]);
		close(output[1]);
		execl("/bin/sh", "sh", "-c", script, (char *)NULL);
		_exit(127);
	}
	close(output[1]);
	for (;;) {
		ssize_t count = read(output[0], buffer, sizeof(buffer));
		if (count < 0 && errno == EINTR)
			continue;
		if (count <= 0)
			break;
		if (write_all(client, buffer, (size_t)count) < 0)
			break;
	}
	close(output[0]);
	while (waitpid(child, &status, 0) < 0 && errno == EINTR)
		;
	write_status(client, status);
}

static void execute_shell(int client)
{
	int status = 0;
	pid_t child;

	if (write_all(client, "OPENVEGA_SHELL_READY\n", 21) < 0)
		return;
	child = fork();
	if (child < 0) {
		(void)write_all(client, "ERROR fork\n", 11);
		return;
	}
	if (child == 0) {
		(void)dup2(client, STDIN_FILENO);
		(void)dup2(client, STDOUT_FILENO);
		(void)dup2(client, STDERR_FILENO);
		if (client > STDERR_FILENO)
			close(client);
		execl("/bin/sh", "sh", "-i", (char *)NULL);
		_exit(127);
	}
	while (waitpid(child, &status, 0) < 0 && errno == EINTR)
		;
	write_status(client, status);
}

int main(void)
{
	int server;
	pid_t recovery_supervisor;
	(void)prctl(PR_SET_NAME, "openvega-rootd", 0, 0, 0);
	signal(SIGPIPE, SIG_IGN);
	apply_boot_policy();
	collect_proof();
	if (publish_proof() < 0)
		return 111;
	server = make_server();
	if (server < 0)
		return 112;
	recovery_supervisor = start_recovery_supervisor(server);
	for (;;) {
		char command[4096] = {0};
		int client = accept4(server, NULL, NULL, SOCK_CLOEXEC);
		ssize_t count;
		if (client < 0) {
			if (errno == EINTR)
				continue;
			break;
		}
		if (!authorized_peer(client)) {
			(void)write_all(client, "DENIED\n", 7);
			close(client);
			continue;
		}
		count = read(client, command, sizeof(command) - 1);
		if (count < 0)
			count = 0;
		command[count] = '\0';
		command[strcspn(command, "\r\n")] = '\0';
		if (!strcmp(command, "PING")) {
			(void)write_all(client, "PONG uid=0\n", 11);
		} else if (!strcmp(command, "STATUS")) {
			(void)write_all(client, proof, proof_len);
		} else if (!strcmp(command, "REFRESH")) {
			collect_proof();
			if (publish_proof() == 0)
				(void)write_all(client, "OK\n", 3);
			else
				(void)write_all(client, "ERROR\n", 6);
		} else if (!strcmp(command, "SHELL")) {
			execute_shell(client);
		} else if (!strncmp(command, "EXEC ", 5)) {
			execute_command(client, command + 5);
		} else if (!strcmp(command, "STOP")) {
			(void)write_all(client, "STOPPING\n", 9);
			close(client);
			break;
		} else {
			(void)write_all(client, "COMMANDS PING STATUS REFRESH EXEC STOP\n", 39);
		}
		close(client);
	}
	close(server);
	if (recovery_supervisor > 0)
		(void)kill(recovery_supervisor, SIGTERM);
	unlink(CONTROL_SOCKET);
	return 0;
}
