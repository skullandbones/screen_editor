#include "../include/buffer.h"
/*==============================================================================
 * MEMORY.C: Virtual Slot Allocator, Paging Engine & Far RAM Abstraction
 *
 * Purpose:
 *   Implements virtual slot allocation, Far RAM banking abstraction,
 *   line chaining, and memory metrics calculation.
 *   C semantic equivalent to src/core/memory.asm.
 *
 * Part of SE.COM / Multi-Platform Modular Screen Editor Architecture
 *============================================================================*/

#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include "../include/config.h"
#include "../include/memory.h"
#include "../include/hal.h"

#ifdef __CPM__
static uint16_t   s_next_fresh_slot = 0;
static uint16_t   s_first_free_slot = SLOT_TERM;
static uint16_t   s_total_allocations = 0;
static far_slot_t s_slot_io;

void mem_init_paging(void)
{
    s_next_fresh_slot = 0;
    s_first_free_slot = SLOT_TERM;
    s_total_allocations = 0;
    hal_mem_init();
}

uint16_t mem_alloc_slot(void)
{
    uint16_t slot_id;
    uint16_t max_slots = (uint16_t)g_ext_bank_count * 256;
    if (max_slots == 0 || max_slots > MAX_ACTIVE_SLOTS) {
        max_slots = MAX_ACTIVE_SLOTS;
    }
    if (s_first_free_slot != SLOT_TERM) {
        slot_id = s_first_free_slot;
        if (hal_mem_read_slot(slot_id, (uint8_t *)&s_slot_io) == 0) {
            s_first_free_slot = s_slot_io.next_slot;
        } else {
            s_first_free_slot = SLOT_TERM;
        }
        s_total_allocations++;
        return slot_id;
    }
    if (s_next_fresh_slot < max_slots) {
        slot_id = s_next_fresh_slot++;
        s_total_allocations++;
        return slot_id;
    }
    return SLOT_TERM;
}

void mem_free_slot(uint16_t slot_id)
{
    if (slot_id < MAX_ACTIVE_SLOTS) {
        s_slot_io.next_slot = s_first_free_slot;
        hal_mem_write_slot(slot_id, (const uint8_t *)&s_slot_io);
        s_first_free_slot = slot_id;
        if (s_total_allocations > 0) {
            s_total_allocations--;
        }
    }
}
#else
#ifndef MAX_ACTIVE_SLOTS
#define MAX_ACTIVE_SLOTS        4096
#endif

#define SLOT_BITMAP_BYTES       ((MAX_ACTIVE_SLOTS + 7) / 8)
static uint8_t    s_slot_bitmap[SLOT_BITMAP_BYTES];
static uint16_t   s_free_slot_hint = 0;
static uint16_t   s_total_allocations = 0;
static const uint8_t s_bit_mask[8] = {
    0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80
};
static far_slot_t s_slot_io;

static int is_slot_allocated(uint16_t id)
{
    return (s_slot_bitmap[id >> 3] & s_bit_mask[id & 7]) != 0;
}

static void set_slot_allocated(uint16_t id)
{
    s_slot_bitmap[id >> 3] |= s_bit_mask[id & 7];
}

static void clear_slot_allocated(uint16_t id)
{
    s_slot_bitmap[id >> 3] &= (uint8_t)~s_bit_mask[id & 7];
}

void mem_init_paging(void)
{
    memset(s_slot_bitmap, 0, sizeof(s_slot_bitmap));
    s_free_slot_hint = 0;
    s_total_allocations = 0;
    hal_mem_init();
}

uint16_t mem_alloc_slot(void)
{
    uint16_t idx;
    uint16_t i;
    if (s_total_allocations >= MAX_ACTIVE_SLOTS) {
        return SLOT_TERM;
    }
    idx = s_free_slot_hint;
    for (i = 0; i < MAX_ACTIVE_SLOTS; i++) {
        if (!is_slot_allocated(idx)) {
            set_slot_allocated(idx);
            s_free_slot_hint = (uint16_t)((idx + 1 < MAX_ACTIVE_SLOTS) ?
                                          (idx + 1) : 0);
            s_total_allocations++;
            return idx;
        }
        idx++;
        if (idx >= MAX_ACTIVE_SLOTS) {
            idx = 0;
        }
    }
    return SLOT_TERM;
}

void mem_free_slot(uint16_t slot_id)
{
    if (slot_id < MAX_ACTIVE_SLOTS && is_slot_allocated(slot_id)) {
        clear_slot_allocated(slot_id);
        if (s_total_allocations > 0) {
            s_total_allocations--;
        }
        if (slot_id < s_free_slot_hint) {
            s_free_slot_hint = slot_id;
        }
    }
}
#endif

void mem_free_line_chain(uint16_t slot_id)
{
    uint16_t cur = slot_id;
    uint16_t next;
    uint16_t guard = 0;

    while (cur != SLOT_TERM && cur < MAX_ACTIVE_SLOTS && guard < 65535) {
        if (hal_mem_read_slot(cur, (uint8_t *)&s_slot_io) != 0) {
            break;
        }
        next = s_slot_io.next_slot;
        mem_free_slot(cur);
        cur = next;
        guard++;
    }
}

#ifndef __CPM__
int mem_write_slot(uint16_t slot_id, const uint8_t *src)
{
    if (slot_id >= MAX_ACTIVE_SLOTS || !is_slot_allocated(slot_id) || !src) {
        return -1;
    }
    return hal_mem_write_slot(slot_id, src);
}

int mem_read_slot(uint16_t slot_id, uint8_t *dest)
{
    if (slot_id >= MAX_ACTIVE_SLOTS || !is_slot_allocated(slot_id) || !dest) {
        return -1;
    }
    return hal_mem_read_slot(slot_id, dest);
}
#endif

int mem_write_line(uint16_t *start_slot, const char *text, uint16_t len)
{
    uint16_t bytes_remaining = len;
    uint16_t offset = 0;
    uint16_t prev_slot = SLOT_TERM;
    uint16_t first_slot = SLOT_TERM;

    if (!start_slot || !text) {
        return -1;
    }

    if (*start_slot != SLOT_TERM) {
        mem_free_line_chain(*start_slot);
        *start_slot = SLOT_TERM;
    }

    if (len == 0) {
        *start_slot = SLOT_TERM;
        return 0;
    }

    while (bytes_remaining > 0) {
        uint16_t cur_slot = mem_alloc_slot();
        uint16_t chunk_len;

        if (cur_slot == SLOT_TERM) {
            if (first_slot != SLOT_TERM) {
                mem_free_line_chain(first_slot);
            }
            *start_slot = SLOT_TERM;
            return -1;
        }

        if (first_slot == SLOT_TERM) {
            first_slot = cur_slot;
        }
        if (prev_slot != SLOT_TERM) {
            if (hal_mem_read_slot(prev_slot,
                                  (uint8_t *)&s_slot_io) == 0) {
                s_slot_io.next_slot = cur_slot;
                hal_mem_write_slot(prev_slot,
                                   (const uint8_t *)&s_slot_io);
            }
        }

        chunk_len = bytes_remaining;
        if (chunk_len > FAR_SLOT_PAYLOAD) {
            chunk_len = FAR_SLOT_PAYLOAD;
        }

        s_slot_io.next_slot = SLOT_TERM;
        memcpy(s_slot_io.payload, text + offset, chunk_len);
        if (chunk_len < FAR_SLOT_PAYLOAD) {
            s_slot_io.payload[chunk_len] = '\0';
        }
        hal_mem_write_slot(cur_slot, (const uint8_t *)&s_slot_io);

        bytes_remaining -= chunk_len;
        offset += chunk_len;
        prev_slot = cur_slot;
    }

    *start_slot = first_slot;
    return 0;
}

uint16_t mem_read_line(uint16_t start_slot, char *dest, uint16_t max_len)
{
    uint16_t cur_slot = start_slot;
    uint16_t bytes_copied = 0;
    uint16_t guard = 0;

    if (!dest || max_len == 0) {
        return 0;
    }

    dest[0] = '\0';

    while (cur_slot != SLOT_TERM && cur_slot < MAX_ACTIVE_SLOTS &&
           guard < 65535) {
        uint16_t chunk_len = FAR_SLOT_PAYLOAD;
        uint16_t actual_len;

        if (hal_mem_read_slot(cur_slot, (uint8_t *)&s_slot_io) != 0) {
            break;
        }

        for (actual_len = 0; actual_len < chunk_len; actual_len++) {
            if (s_slot_io.payload[actual_len] == '\0') {
                break;
            }
        }

        if (bytes_copied + actual_len > max_len) {
            actual_len = max_len - bytes_copied;
        }

        if (actual_len > 0) {
            memcpy(dest + bytes_copied, s_slot_io.payload,
                   actual_len);
            bytes_copied += actual_len;
        }

        if (bytes_copied >= max_len) {
            break;
        }

        cur_slot = s_slot_io.next_slot;
        guard++;
    }

    dest[bytes_copied] = '\0';
    return bytes_copied;
}

#ifndef __CPM__
int mem_ensure_page_resident(uint16_t page_id)
{
    (void)page_id;
    return 0;
}

void mem_cleanup_swap(void)
{
    /* Clean up any temporary swap artifacts */
}

uint16_t mem_get_free_slots(void)
{
    if (s_total_allocations >= MAX_ACTIVE_SLOTS) {
        return 0;
    }
    return (uint16_t)(MAX_ACTIVE_SLOTS - s_total_allocations);
}

uint32_t mem_get_free_kb(void)
{
    uint16_t free_slots = mem_get_free_slots();
    return (uint32_t)(free_slots >> 3);
}
#endif
