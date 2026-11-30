#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#ifndef CONTROL_SOCKET
#define CONTROL_SOCKET "/run/devmode/openvega-root.sock"
#endif

static int write_all(int fd, const void *buffer, size_t length)
{
	const char *cursor = buffer;
	while (length) {
		ssize_t count = write(fd, cursor, length);
		if (count < 0 && errno == EINTR)
			continue;
		if (count <= 0)
			return -1;
		cursor += count;
		length -= (size_t)count;
	}
	return 0;
}

static int await_shell_ready(int fd)
{
	static const char expected[] = "OPENVEGA_SHELL_READY\n";
	char line[sizeof(expected)];
	size_t used = 0;

	while (used + 1 < sizeof(line)) {
		ssize_t count = read(fd, line + used, 1);
		if (count < 0 && errno == EINTR)
			continue;
		if (count <= 0)
			return -1;
		if (line[used++] == '\n')
			break;
	}
	line[used] = '\0';
	return strcmp(line, expected) == 0 ? 0 : -1;
}

static int relay_shell(int fd)
{
	char buffer[4096];
	int input_open = 1;
	struct pollfd streams[2] = {
		{ .fd = STDIN_FILENO, .events = POLLIN },
		{ .fd = fd, .events = POLLIN },
	};

	if (await_shell_ready(fd) < 0) {
		fprintf(stderr, "root helper did not start a shell\n");
		return 71;
	}
	for (;;) {
		int result = poll(streams, 2, -1);
		if (result < 0 && errno == EINTR)
			continue;
		if (result < 0)
			return 72;
		if (input_open && (streams[0].revents & (POLLIN | POLLHUP))) {
			ssize_t count = read(STDIN_FILENO, buffer, sizeof(buffer));
			if (count < 0 && errno == EINTR)
				continue;
			if (count <= 0) {
				shutdown(fd, SHUT_WR);
				streams[0].fd = -1;
				input_open = 0;
			} else if (write_all(fd, buffer, (size_t)count) < 0) {
				return 73;
			}
		}
		if (streams[1].revents & (POLLIN | POLLHUP)) {
			ssize_t count = read(fd, buffer, sizeof(buffer));
			if (count < 0 && errno == EINTR)
				continue;
			if (count < 0)
				return 74;
			if (count == 0)
				return 0;
			if (write_all(STDOUT_FILENO, buffer, (size_t)count) < 0)
				return 75;
		}
	}
}

int main(int argc, char **argv)
{
	struct sockaddr_un address;
	char request[4096] = "EXEC ";
	char response[4096];
	size_t used = 5;
	int fd;
	int interactive;
	signal(SIGPIPE, SIG_IGN);

	if (argc < 2) {
		fprintf(stderr, "usage: %s command [arguments ...]\n", argv[0]);
		return 64;
	}
	interactive = argc == 2 && strcmp(argv[1], "/bin/sh") == 0;
	if (interactive) {
		memcpy(request, "SHELL\n", 6);
		used = 6;
	}
	for (int index = interactive ? argc : 1; index < argc; ++index) {
		size_t length = strlen(argv[index]);
		if (used + length + 2 >= sizeof(request)) {
			fprintf(stderr, "command too long\n");
			return 65;
		}
		if (index > 1)
			request[used++] = ' ';
		memcpy(request + used, argv[index], length);
		used += length;
	}
	request[used++] = '\n';
	fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
	if (fd < 0) {
		perror("socket");
		return 66;
	}
	memset(&address, 0, sizeof(address));
	address.sun_family = AF_UNIX;
	strcpy(address.sun_path, CONTROL_SOCKET);
	if (connect(fd, (struct sockaddr *)&address, sizeof(address)) < 0) {
		perror("connect");
		close(fd);
		return 67;
	}
	if (write_all(fd, request, used) < 0) {
		perror("write");
		close(fd);
		return 68;
	}
	if (interactive) {
		int result = relay_shell(fd);
		close(fd);
		return result;
	}
	shutdown(fd, SHUT_WR);
	for (;;) {
		ssize_t count = read(fd, response, sizeof(response));
		if (count < 0 && errno == EINTR)
			continue;
		if (count < 0) {
			perror("read");
			close(fd);
			return 69;
		}
		if (count == 0)
			break;
		if (write_all(STDOUT_FILENO, response, (size_t)count) < 0) {
			close(fd);
			return 70;
		}
	}
	close(fd);
	return 0;
}
