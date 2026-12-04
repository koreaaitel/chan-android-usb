/* SPDX-License-Identifier: MIT OR GPL-2.0-only */
/* Copyright (c) 2026 KoreaAITel */
/*** MODULEINFO
	<support_level>extended</support_level>
 ***/

#include "asterisk.h"

#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>

#include "asterisk/astobj2.h"
#include "asterisk/causes.h"
#include "asterisk/channel.h"
#include "asterisk/config.h"
#include "asterisk/format_cache.h"
#include "asterisk/format_cap.h"
#include "asterisk/frame.h"
#include "asterisk/json.h"
#include "asterisk/message.h"
#include "asterisk/module.h"
#include "asterisk/pbx.h"
#include "asterisk/utils.h"
#include "asterisk/uuid.h"

#define MEDIA_BYTES 4096
#define ANSWER_TIMEOUT_MS 6500
#define SMS_PACKET_BYTES 8192
#define SMS_BODY_BYTES 4000
#define DEVICE_NAME_BYTES 32
#define CALLER_NUMBER_BYTES 21

static struct sockaddr_un listener_address = { .sun_family = AF_UNIX };
static struct sockaddr_un outbound_address = { .sun_family = AF_UNIX };
static struct sockaddr_un sms_address = { .sun_family = AF_UNIX };
static char inbound_context[AST_MAX_CONTEXT] = "from-android-usb";
static char inbound_extension[AST_MAX_EXTENSION] = "s";
static char sms_context[AST_MAX_CONTEXT] = "from-android-usb-sms";
static int listener = -1;
static int listening;
static pthread_t worker;

struct usb_call {
	int fd;
	int outbound;
	char destination[DEVICE_NAME_BYTES + CALLER_NUMBER_BYTES + 2];
	int answered;
	struct ast_frame frame;
	unsigned char pcm[AST_FRIENDLY_OFFSET + MEDIA_BYTES];
};

static int send_control(int fd, char control)
{
	return send(fd, &control, 1, MSG_NOSIGNAL) == 1 ? 0 : -1;
}

static int valid_phone_number(const char *number)
{
	if (*number == '+') {
		++number;
	}
	return *number && strlen(number) <= 20 && strspn(number, "0123456789") == strlen(number);
}

static int valid_device(const char *name)
{
	size_t length = strlen(name);
	return length > 0 && length <= DEVICE_NAME_BYTES && strcmp(name, "lms")
		&& strspn(name, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-") == length;
}

static int android_sms_send(const struct ast_msg *msg, const char *to, const char *from)
{
	const char *body = ast_msg_get_body(msg);
	const char *number;
	const char *separator;
	const char *transport = "sms";
	char device[DEVICE_NAME_BYTES + 1] = "";
	struct ast_json *json;
	struct pollfd peer;
	char id[AST_UUID_STR_LEN];
	char *wire;
	char reply;
	int fd;
	int result = -1;
	size_t size;

	if (!sms_address.sun_path[0] || !ast_begins_with(to, "androidusb:")) {
		return -1;
	}
	number = to + strlen("androidusb:");
	separator = strchr(number, ':');
	if (separator && !ast_begins_with(number, "lms:")) {
		if (separator == number || separator - number > DEVICE_NAME_BYTES) {
			return -1;
		}
		memcpy(device, number, separator - number);
		if (!valid_device(device)) {
			return -1;
		}
		number = separator + 1;
	}
	if (ast_begins_with(number, "lms:")) {
		transport = "lms";
		number += strlen("lms:");
	}
	if (!valid_phone_number(number) || ast_strlen_zero(body) || strlen(body) > SMS_BODY_BYTES) {
		return -1;
	}
	ast_uuid_generate_str(id, sizeof(id));
	json = ast_json_pack("{s:s,s:s,s:s,s:s,s:s}", "id", id, "to", number, "body", body,
		"transport", transport, "device", device);
	if (!json) {
		return -1;
	}
	wire = ast_json_dump_string(json);
	ast_json_unref(json);
	if (!wire) {
		return -1;
	}
	size = strlen(wire);
	fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
	if (fd >= 0) {
		peer = (struct pollfd) { .fd = fd, .events = POLLIN };
		if (size <= SMS_PACKET_BYTES && !connect(fd, (struct sockaddr *) &sms_address, sizeof(sms_address))
			&& send(fd, wire, size, MSG_NOSIGNAL) == size && poll(&peer, 1, 7500) == 1
			&& recv(fd, &reply, 1, MSG_TRUNC) == 1 && reply == 'K') {
			result = 0;
		}
		close(fd);
	}
	ast_json_free(wire);
	return result;
}

static const struct ast_msg_tech android_sms = {
	.name = "androidusb",
	.msg_send = android_sms_send,
};

static const char *sms_field(struct ast_json *json, const char *key)
{
	const char *value = ast_json_string_get(ast_json_object_get(json, key));
	return value ? value : "";
}

static int queue_sms_event(const char *wire, size_t size)
{
	struct ast_json *json = ast_json_load_buf(wire, size, NULL);
	struct ast_msg *msg = NULL;
	const char *event;
	const char *address;
	const char *body;
	const char *id;
	const char *parts;
	const char *error;
	const char *transport;
	const char *device;
	int result = -1;

	if (!json) {
		return -1;
	}
	event = sms_field(json, "event");
	address = sms_field(json, "address");
	body = sms_field(json, "body");
	id = sms_field(json, "id");
	parts = sms_field(json, "parts");
	error = sms_field(json, "error");
	transport = sms_field(json, "transport");
	device = sms_field(json, "device");
	if (ast_strlen_zero(transport)) {
		transport = "sms";
	}
	if ((strcmp(event, "received") && strcmp(event, "sent") && strcmp(event, "failed"))
		|| (strcmp(transport, "sms") && strcmp(transport, "lms"))
		|| (device[0] && !valid_device(device))
		|| ast_strlen_zero(address) || strlen(address) > 64 || strlen(body) > SMS_BODY_BYTES
		|| ast_strlen_zero(id) || strlen(id) >= AST_UUID_STR_LEN || strlen(parts) > 3 || strlen(error) > 16) {
		goto cleanup;
	}
	msg = ast_msg_alloc();
	if (!msg) {
		goto cleanup;
	}
	if (ast_msg_set_from(msg, "androidusb:%s%s%s", device, device[0] ? ":" : "", address)
		|| ast_msg_set_to(msg, "androidusb:%s", device[0] ? device : "inbound")
		|| ast_msg_set_body(msg, "%s", body) || ast_msg_set_context(msg, "%s", sms_context)
		|| ast_msg_set_exten(msg, "%s", "s") || ast_msg_set_tech(msg, "%s", "androidusb")
		|| ast_msg_set_var(msg, "androidusb_event", event) || ast_msg_set_var(msg, "androidusb_id", id)
		|| ast_msg_set_var(msg, "androidusb_parts", parts) || ast_msg_set_var(msg, "androidusb_error", error)
		|| ast_msg_set_var(msg, "androidusb_transport", transport)
		|| ast_msg_set_var(msg, "androidusb_device", device)) {
		ast_msg_destroy(msg);
		goto cleanup;
	}
	result = ast_msg_queue(msg);

cleanup:
	ast_json_unref(json);
	return result;
}

static int android_answer(struct ast_channel *chan)
{
	struct usb_call *call = ast_channel_tech_pvt(chan);
	struct pollfd peer;
	char event;

	if (!call) {
		return -1;
	}
	if (call->answered) {
		return 0;
	}
	if (call->outbound) {
		return -1;
	}
	peer = (struct pollfd) { .fd = call->fd, .events = POLLIN };
	if (send_control(call->fd, 'A') || poll(&peer, 1, ANSWER_TIMEOUT_MS) != 1
		|| recv(call->fd, &event, 1, MSG_TRUNC) != 1 || event != 'K') {
		ast_channel_hangupcause_set(chan, AST_CAUSE_NORMAL_TEMPORARY_FAILURE);
		return -1;
	}
	call->answered = 1;
	ast_setstate(chan, AST_STATE_UP);
	return 0;
}

static int android_hangup(struct ast_channel *chan)
{
	struct usb_call *call = ast_channel_tech_pvt(chan);

	if (call) {
		ast_channel_set_fd(chan, 0, -1);
		ast_channel_tech_pvt_set(chan, NULL);
		send_control(call->fd, 'X');
		close(call->fd);
		ast_free(call);
		ast_module_unref(ast_module_info->self);
	}
	return 0;
}

static struct ast_frame *android_read(struct ast_channel *chan)
{
	struct usb_call *call = ast_channel_tech_pvt(chan);
	unsigned char packet[1 + MEDIA_BYTES];
	ssize_t n;

	if (!call) {
		return NULL;
	}
	n = recv(call->fd, packet, sizeof(packet), MSG_TRUNC);
	if (n < 0 && (errno == EAGAIN || errno == EINTR)) {
		return &ast_null_frame;
	}
	if (n == 1 && call->outbound) {
		switch (packet[0]) {
		case 'R':
			call->frame = (struct ast_frame) {
				.frametype = AST_FRAME_CONTROL, .subclass.integer = AST_CONTROL_RINGING,
				.src = "AndroidUSB",
			};
			return &call->frame;
		case 'K':
			call->answered = 1;
			call->frame = (struct ast_frame) {
				.frametype = AST_FRAME_CONTROL, .subclass.integer = AST_CONTROL_ANSWER,
				.src = "AndroidUSB",
			};
			return &call->frame;
		case 'B':
			ast_channel_hangupcause_set(chan, AST_CAUSE_USER_BUSY);
			return NULL;
		case 'F':
			ast_channel_hangupcause_set(chan, AST_CAUSE_NORMAL_TEMPORARY_FAILURE);
			return NULL;
		}
	}
	if (n == 1 && packet[0] == 'K') {
		return &ast_null_frame;
	}
	if (n <= 0 || packet[0] == 'X') {
		ast_channel_hangupcause_set(chan, AST_CAUSE_NORMAL_CLEARING);
		return NULL;
	}
	if (packet[0] != 'D' || n > sizeof(packet) || n < 3 || (n - 1) % 2) {
		ast_channel_hangupcause_set(chan, AST_CAUSE_PROTOCOL_ERROR);
		return NULL;
	}
	if (!call->answered) {
		return &ast_null_frame;
	}
	memcpy(call->pcm + AST_FRIENDLY_OFFSET, packet + 1, n - 1);
	call->frame = (struct ast_frame) {
		.frametype = AST_FRAME_VOICE,
		.subclass.format = ast_format_slin16,
		.data.ptr = call->pcm + AST_FRIENDLY_OFFSET,
		.datalen = n - 1,
		.samples = (n - 1) / 2,
		.offset = AST_FRIENDLY_OFFSET,
		.src = "AndroidUSB",
	};
	return &call->frame;
}

static int android_write(struct ast_channel *chan, struct ast_frame *frame)
{
	struct usb_call *call = ast_channel_tech_pvt(chan);
	unsigned char packet[1 + MEDIA_BYTES] = { 'U' };
	ssize_t n;

	if (!call || !call->answered || frame->frametype != AST_FRAME_VOICE) {
		return 0;
	}
	if (ast_format_cmp(frame->subclass.format, ast_format_slin16) != AST_FORMAT_CMP_EQUAL
		|| frame->datalen <= 0 || frame->datalen > MEDIA_BYTES || frame->datalen % 2) {
		return -1;
	}
	memcpy(packet + 1, frame->data.ptr, frame->datalen);
	n = send(call->fd, packet, frame->datalen + 1, MSG_NOSIGNAL);
	if (n < 0 && (errno == EAGAIN || errno == EINTR)) {
		return 0; /* Drop late media instead of blocking Asterisk's channel thread. */
	}
	return n == frame->datalen + 1 ? 0 : -1;
}

static struct ast_channel_tech android_tech;

static void attach_channel(struct ast_channel *chan, struct usb_call *call, const char *device)
{
	ast_module_ref(ast_module_info->self);
	ast_channel_tech_set(chan, &android_tech);
	ast_channel_tech_pvt_set(chan, call);
	ast_channel_set_fd(chan, 0, call->fd);
	ast_channel_nativeformats_set(chan, android_tech.capabilities);
	ast_channel_set_readformat(chan, ast_format_slin16);
	ast_channel_set_rawreadformat(chan, ast_format_slin16);
	ast_channel_set_writeformat(chan, ast_format_slin16);
	ast_channel_set_rawwriteformat(chan, ast_format_slin16);
	if (device[0]) {
		pbx_builtin_setvar_helper(chan, "ANDROIDUSB_DEVICE", device);
	}
}

static struct ast_channel *android_request(const char *type, struct ast_format_cap *cap,
	const struct ast_assigned_ids *assignedids, const struct ast_channel *requestor,
	const char *data, int *cause)
{
	char device[DEVICE_NAME_BYTES + 1] = "";
	const char *slash;
	const char *number;
	struct ast_channel *chan;
	struct usb_call *call;
	int fd;

	*cause = AST_CAUSE_CHANNEL_UNACCEPTABLE;
	if (!outbound_address.sun_path[0] || ast_strlen_zero(data)) {
		return NULL;
	}
	slash = strchr(data, '/');
	number = slash ? slash + 1 : data;
	if (slash) {
		if (slash == data || slash - data > DEVICE_NAME_BYTES) {
			return NULL;
		}
		memcpy(device, data, slash - data);
		if (!valid_device(device)) {
			return NULL;
		}
	}
	if (!valid_phone_number(number)) {
		*cause = AST_CAUSE_INVALID_NUMBER_FORMAT;
		return NULL;
	}
	*cause = AST_CAUSE_REQUESTED_CHAN_UNAVAIL;
	fd = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
	if (fd < 0) {
		return NULL;
	}
	if (connect(fd, (struct sockaddr *) &outbound_address, sizeof(outbound_address))) {
		close(fd);
		return NULL;
	}
	call = ast_calloc(1, sizeof(*call));
	if (!call) {
		close(fd);
		return NULL;
	}
	call->fd = fd;
	call->outbound = 1;
	ast_copy_string(call->destination, data, sizeof(call->destination));
	chan = ast_channel_alloc(1, AST_STATE_DOWN, NULL, NULL, NULL, NULL, NULL,
		assignedids, requestor, 0, "AndroidUSB/%s-out-%08x", device[0] ? device : "usb", (unsigned) ast_random());
	if (!chan) {
		close(fd);
		ast_free(call);
		return NULL;
	}
	attach_channel(chan, call, device);
	ast_channel_unlock(chan);
	return chan;
}

static int android_call(struct ast_channel *chan, const char *destination, int timeout)
{
	struct usb_call *call = ast_channel_tech_pvt(chan);
	char packet[1 + sizeof(call->destination)] = { 'O' };
	size_t length;

	if (!call || !call->outbound || ast_channel_state(chan) != AST_STATE_DOWN) {
		return -1;
	}
	length = strlen(call->destination);
	memcpy(packet + 1, call->destination, length);
	return send(call->fd, packet, length + 1, MSG_NOSIGNAL) == length + 1 ? 0 : -1;
}

static struct ast_channel_tech android_tech = {
	.type = "AndroidUSB",
	.description = "Android USB carrier phone channel",
	.requester = android_request,
	.call = android_call,
	.answer = android_answer,
	.hangup = android_hangup,
	.read = android_read,
	.write = android_write,
};

static int start_inbound(int fd, const char *device, const char *caller_number)
{
	struct usb_call *call;
	struct ast_channel *chan;

	call = ast_calloc(1, sizeof(*call));
	if (!call) {
		return -1;
	}
	chan = ast_channel_alloc(1, AST_STATE_RING, caller_number, NULL, NULL, inbound_extension,
		inbound_context, NULL, NULL, 0, "AndroidUSB/%s", device[0] ? device : "inbound");
	if (!chan) {
		ast_free(call);
		return -1;
	}
	call->fd = fd;
	attach_channel(chan, call, device);
	ast_channel_unlock(chan);
	if (ast_pbx_start(chan)) {
		ast_hangup(chan);
	}
	return 0; /* The channel took ownership of fd, including on PBX startup failure. */
}

static void *listen_for_calls(void *unused)
{
	struct pollfd incoming = { .fd = listener, .events = POLLIN };

	while (ast_atomic_fetchadd_int(&listening, 0)) {
		struct pollfd peer;
		int fd;
		char packet[1 + SMS_PACKET_BYTES];
		ssize_t size;

		if (poll(&incoming, 1, 250) <= 0) {
			continue;
		}
		fd = accept4(listener, NULL, NULL, SOCK_NONBLOCK | SOCK_CLOEXEC);
		if (fd < 0) {
			continue;
		}
		peer = (struct pollfd) { .fd = fd, .events = POLLIN };
		size = poll(&peer, 1, 500) == 1 ? recv(fd, packet, sizeof(packet), MSG_TRUNC) : -1;
		if (ast_atomic_fetchadd_int(&listening, 0)) {
			if (size >= 1 && size <= 1 + DEVICE_NAME_BYTES && packet[0] == 'R') {
				packet[size] = '\0';
				if ((size == 1 || (strlen(packet + 1) == size - 1 && valid_device(packet + 1)))
					&& !start_inbound(fd, packet + 1, NULL)) {
					continue;
				}
			}
			if (size >= 3 && size <= 2 + DEVICE_NAME_BYTES + CALLER_NUMBER_BYTES && packet[0] == 'I') {
				char *device = packet + 1;
				char *separator = memchr(device, '\0', size - 1);
				char *number = separator ? separator + 1 : NULL;
				packet[size] = '\0';
				if (number && !memchr(number, '\0', packet + size - number)
					&& (!*device || valid_device(device)) && valid_phone_number(number)
					&& !start_inbound(fd, device, number)) {
					continue;
				}
			}
			if (sms_address.sun_path[0] && size > 1 && size <= sizeof(packet) && packet[0] == 'M') {
				send_control(fd, queue_sms_event(packet + 1, size - 1) ? 'X' : 'K');
			}
		}
		close(fd);
	}
	return NULL;
}

static int read_config(void)
{
	struct ast_flags flags = { 0 };
	struct ast_config *cfg = ast_config_load("android_usb.conf", flags);
	const char *path;
	const char *context;
	const char *extension;
	const char *sms_socket;
	const char *outbound_socket;
	const char *messages;
	int valid;

	if (!cfg || cfg == CONFIG_STATUS_FILEINVALID) {
		return -1;
	}
	path = ast_variable_retrieve(cfg, "general", "socket");
	context = ast_variable_retrieve(cfg, "general", "context");
	extension = ast_variable_retrieve(cfg, "general", "extension");
	sms_socket = ast_variable_retrieve(cfg, "general", "sms_socket");
	outbound_socket = ast_variable_retrieve(cfg, "general", "outbound_socket");
	messages = ast_variable_retrieve(cfg, "general", "sms_context");
	valid = path && path[0] == '/' && strlen(path) < sizeof(listener_address.sun_path)
		&& (!context || (!ast_strlen_zero(context) && strlen(context) < sizeof(inbound_context)))
		&& (!extension || (!ast_strlen_zero(extension) && strlen(extension) < sizeof(inbound_extension)))
		&& (!sms_socket || (sms_socket[0] == '/' && strlen(sms_socket) < sizeof(sms_address.sun_path)
			&& strcmp(sms_socket, path)))
		&& (!outbound_socket || (outbound_socket[0] == '/' && strlen(outbound_socket) < sizeof(outbound_address.sun_path)
			&& strcmp(outbound_socket, path) && (!sms_socket || strcmp(outbound_socket, sms_socket))))
		&& (!messages || (!ast_strlen_zero(messages) && strlen(messages) < sizeof(sms_context)));
	if (valid) {
		ast_copy_string(listener_address.sun_path, path, sizeof(listener_address.sun_path));
		ast_copy_string(inbound_context, context ? context : "from-android-usb", sizeof(inbound_context));
		ast_copy_string(inbound_extension, extension ? extension : "s", sizeof(inbound_extension));
		ast_copy_string(outbound_address.sun_path, outbound_socket ? outbound_socket : "", sizeof(outbound_address.sun_path));
		ast_copy_string(sms_address.sun_path, sms_socket ? sms_socket : "", sizeof(sms_address.sun_path));
		ast_copy_string(sms_context, messages ? messages : "from-android-usb-sms", sizeof(sms_context));
	}
	ast_config_destroy(cfg);
	return valid ? 0 : -1;
}

static int unload_module(void)
{
	ast_atomic_fetchadd_int(&listening, -1);
	pthread_join(worker, NULL);
	close(listener);
	unlink(listener_address.sun_path);
	if (sms_address.sun_path[0]) {
		ast_msg_tech_unregister(&android_sms);
	}
	ast_channel_unregister(&android_tech);
	ao2_cleanup(android_tech.capabilities);
	android_tech.capabilities = NULL;
	return 0;
}

static int load_module(void)
{
	if (__BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__ || read_config()) {
		ast_log(LOG_ERROR, "AndroidUSB requires a little-endian host and valid android_usb.conf\n");
		return AST_MODULE_LOAD_DECLINE;
	}
	listener = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
	if (listener < 0) {
		return AST_MODULE_LOAD_DECLINE;
	}
	if (bind(listener, (struct sockaddr *) &listener_address, sizeof(listener_address))) {
		ast_log(LOG_ERROR, "Binding AndroidUSB socket %s: %s\n", listener_address.sun_path, strerror(errno));
		close(listener);
		return AST_MODULE_LOAD_DECLINE;
	}
	if (chmod(listener_address.sun_path, 0660) || listen(listener, 4)) {
		goto cleanup_socket;
	}
	android_tech.capabilities = ast_format_cap_alloc(AST_FORMAT_CAP_FLAG_DEFAULT);
	if (!android_tech.capabilities || ast_format_cap_append(android_tech.capabilities, ast_format_slin16, 0)
		|| ast_channel_register(&android_tech)) {
		goto cleanup_capabilities;
	}
	if (sms_address.sun_path[0] && ast_msg_tech_register(&android_sms)) {
		ast_channel_unregister(&android_tech);
		goto cleanup_capabilities;
	}
	ast_atomic_fetchadd_int(&listening, 1);
	if (!ast_pthread_create_background(&worker, NULL, listen_for_calls, NULL)) {
		return AST_MODULE_LOAD_SUCCESS;
	}
	ast_atomic_fetchadd_int(&listening, -1);
	if (sms_address.sun_path[0]) {
		ast_msg_tech_unregister(&android_sms);
	}
	ast_channel_unregister(&android_tech);

cleanup_capabilities:
	ao2_cleanup(android_tech.capabilities);
	android_tech.capabilities = NULL;
cleanup_socket:
	close(listener);
	unlink(listener_address.sun_path);
	return AST_MODULE_LOAD_DECLINE;
}

AST_MODULE_INFO_STANDARD(ASTERISK_GPL_KEY, "Android USB carrier phone channel");
