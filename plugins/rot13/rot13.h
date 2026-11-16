/*==============================================================================
 * ROT13.H: Native Linux Dynamic Shared Object ROT13 Plugin Header
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#ifndef ROT13_H
#define ROT13_H

#include <stdint.h>
#include <stddef.h>
#include "se_plugin_abi.h"

#ifdef __cplusplus
extern "C" {
#endif

const se_plugin_desc_t *se_plugin_get_descriptor(void);

void rot13_transform_buffer(char *buf, uint16_t len);

#ifdef __cplusplus
}
#endif

#endif /* ROT13_H */
