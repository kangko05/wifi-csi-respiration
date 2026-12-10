#pragma once

#include <stdint.h>

/* Byte layout is shared with the arimo firmware; a mixed RX/TX pair must
 * still understand each other. */
#define POWER_WIRE_MAGIC 0xC3
#define POWER_WIRE_COMMAND 0x5B
#define POWER_WIRE_ACK 0x5A
#define POWER_WIRE_COMMAND_TAIL 0xA5

/* RX -> TX: set max TX power to qdbm. */
typedef struct __attribute__((packed)) {
  uint8_t magic;
  uint8_t kind;
  int8_t qdbm;
  uint8_t seq;
  uint8_t tail;
} power_wire_command_t;

/* TX -> RX: power the TX asked for and what the hardware applied. */
typedef struct __attribute__((packed)) {
  uint8_t magic;
  uint8_t kind;
  int8_t req_qdbm;
  int8_t applied_qdbm;
  uint8_t seq;
} power_wire_ack_t;

_Static_assert(sizeof(power_wire_command_t) == 5, "command is 5 bytes");
_Static_assert(sizeof(power_wire_ack_t) == 5, "ack is 5 bytes");
