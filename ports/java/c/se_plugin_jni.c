/*==============================================================================
 * se_plugin_jni.c: JNI Bridge for SE Java Dynamic Shared Object Plugins
 *
 * Implements the 64-bit System V C ABI bridge between SE Java (se-java)
 * and external dynamic plugins (.so), conforming to
 * src/include/se_plugin_abi.h.
 *
 * Line width <= 80 characters strictly enforced.
 *============================================================================*/

#include <jni.h>
#include <dlfcn.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include "se_plugin_abi.h"

typedef struct {
    int active;
    void *handle;
    const se_plugin_desc_t *desc;
    char version[16];
} jni_plugin_slot_t;

#define PLUGIN_MAX_SLOTS 16
static jni_plugin_slot_t s_slots[PLUGIN_MAX_SLOTS];

static char s_host_active_line_buf[1024];
static uint16_t s_host_active_line_len = 0;
static uint16_t s_host_cur_doc_row = 0;
static uint16_t s_host_cur_col = 0;
static uint8_t s_host_doc_modified = 0;
static char s_doc_filename[256];
static char s_last_dl_error[256] = "";

static JNIEnv *s_current_env = NULL;

static jclass g_cls_plugin_mgr = NULL;
static jmethodID g_mid_host_fetch_line = NULL;
static jmethodID g_mid_host_store_line = NULL;
static jmethodID g_mid_host_insert_line = NULL;
static jmethodID g_mid_host_delete_line = NULL;
static jmethodID g_mid_host_clear_doc = NULL;
static jmethodID g_mid_host_get_total_lines = NULL;
static jmethodID g_mid_host_get_cursor_row = NULL;
static jmethodID g_mid_host_get_cursor_col = NULL;
static jmethodID g_mid_host_set_cursor = NULL;
static jmethodID g_mid_host_get_rows = NULL;
static jmethodID g_mid_host_get_cols = NULL;
static jmethodID g_mid_host_putc = NULL;
static jmethodID g_mid_host_print_str = NULL;
static jmethodID g_mid_host_get_key = NULL;
static jmethodID g_mid_host_locate = NULL;
static jmethodID g_mid_host_hide_cursor = NULL;
static jmethodID g_mid_host_show_cursor = NULL;
static jmethodID g_mid_host_redraw_screen = NULL;
static jmethodID g_mid_host_render_status_bar = NULL;
static jmethodID g_mid_host_modal_alert = NULL;
static jmethodID g_mid_host_modal_confirm = NULL;
static jmethodID g_mid_host_get_block_bounds = NULL;
static jmethodID g_mid_host_get_doc_filename = NULL;
static jmethodID g_mid_host_save_file_dialog = NULL;

static uint16_t host_fetch_line(uint16_t row, char *dest, size_t max_len) {
    if (!dest || max_len == 0 || !s_current_env) return 0;
    jstring jstr = (*s_current_env)->CallStaticObjectMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_fetch_line, (jint)row);
    if (!jstr) {
        dest[0] = '\0';
        return 0;
    }
    const char *chars = (*s_current_env)->GetStringUTFChars(
        s_current_env, jstr, NULL);
    size_t len = 0;
    if (chars) {
        len = strlen(chars);
        if (len >= max_len) len = max_len - 1;
        memcpy(dest, chars, len);
        dest[len] = '\0';
        (*s_current_env)->ReleaseStringUTFChars(s_current_env, jstr, chars);
    } else {
        dest[0] = '\0';
    }
    (*s_current_env)->DeleteLocalRef(s_current_env, jstr);
    return (uint16_t)len;
}

static int host_store_line(uint16_t row, const char *src) {
    if (!s_current_env) return -1;
    jstring jstr = (*s_current_env)->NewStringUTF(
        s_current_env, src ? src : "");
    jint res = (*s_current_env)->CallStaticIntMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_store_line,
        (jint)row, jstr);
    (*s_current_env)->DeleteLocalRef(s_current_env, jstr);
    return res;
}

static int host_insert_line(uint16_t row, const char *src) {
    if (!s_current_env) return -1;
    jstring jstr = (*s_current_env)->NewStringUTF(
        s_current_env, src ? src : "");
    jint res = (*s_current_env)->CallStaticIntMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_insert_line,
        (jint)row, jstr);
    (*s_current_env)->DeleteLocalRef(s_current_env, jstr);
    return res;
}

static int host_delete_line(uint16_t row) {
    if (!s_current_env) return -1;
    return (*s_current_env)->CallStaticIntMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_delete_line, (jint)row);
}

static void host_clear_document(void) {
    if (!s_current_env) return;
    (*s_current_env)->CallStaticVoidMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_clear_doc);
}

static uint16_t host_get_total_lines(void) {
    if (!s_current_env) return 0;
    return (uint16_t)(*s_current_env)->CallStaticIntMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_get_total_lines);
}

static void host_get_cursor(uint16_t *row, uint16_t *col) {
    if (!s_current_env) return;
    if (row) {
        *row = (uint16_t)(*s_current_env)->CallStaticIntMethod(
            s_current_env, g_cls_plugin_mgr, g_mid_host_get_cursor_row);
    }
    if (col) {
        *col = (uint16_t)(*s_current_env)->CallStaticIntMethod(
            s_current_env, g_cls_plugin_mgr, g_mid_host_get_cursor_col);
    }
}

static void host_set_cursor(uint16_t row, uint16_t col) {
    if (!s_current_env) return;
    (*s_current_env)->CallStaticVoidMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_set_cursor,
        (jint)row, (jint)col);
}

static void host_get_geometry(uint8_t *rows, uint8_t *cols) {
    if (!s_current_env) return;
    if (rows) {
        *rows = (uint8_t)(*s_current_env)->CallStaticIntMethod(
            s_current_env, g_cls_plugin_mgr, g_mid_host_get_rows);
    }
    if (cols) {
        *cols = (uint8_t)(*s_current_env)->CallStaticIntMethod(
            s_current_env, g_cls_plugin_mgr, g_mid_host_get_cols);
    }
}

static void host_putc(char c) {
    if (!s_current_env) return;
    (*s_current_env)->CallStaticVoidMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_putc,
        (jchar)(unsigned char)c);
}

static void host_print_str(const char *str) {
    if (!s_current_env || !str) return;
    jstring jstr = (*s_current_env)->NewStringUTF(s_current_env, str);
    (*s_current_env)->CallStaticVoidMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_print_str, jstr);
    (*s_current_env)->DeleteLocalRef(s_current_env, jstr);
}

static int host_get_key(void) {
    if (!s_current_env) return 0;
    return (*s_current_env)->CallStaticIntMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_get_key);
}

static int host_check_key(void) {
    struct pollfd pfd;
    pfd.fd = STDIN_FILENO;
    pfd.events = POLLIN;
    pfd.revents = 0;
    return poll(&pfd, 1, 0) > 0 ? 1 : 0;
}

static void host_locate(uint8_t row, uint8_t col) {
    if (!s_current_env) return;
    (*s_current_env)->CallStaticVoidMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_locate,
        (jint)row, (jint)col);
}

static void host_hide_cursor(void) {
    if (!s_current_env) return;
    (*s_current_env)->CallStaticVoidMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_hide_cursor);
}

static void host_show_cursor(void) {
    if (!s_current_env) return;
    (*s_current_env)->CallStaticVoidMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_show_cursor);
}

static void host_set_status_msg(const char *msg) {
    (void)msg;
}

static void host_redraw_screen(void) {
    if (!s_current_env) return;
    (*s_current_env)->CallStaticVoidMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_redraw_screen);
}

static void host_render_status_bar(void) {
    if (!s_current_env) return;
    (*s_current_env)->CallStaticVoidMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_render_status_bar);
}

static void host_modal_alert(const char *title, const char *msg1,
                             const char *msg2) {
    if (!s_current_env) return;
    jstring jt = (*s_current_env)->NewStringUTF(
        s_current_env, title ? title : "");
    jstring jm1 = (*s_current_env)->NewStringUTF(
        s_current_env, msg1 ? msg1 : "");
    jstring jm2 = (*s_current_env)->NewStringUTF(
        s_current_env, msg2 ? msg2 : "");
    (*s_current_env)->CallStaticVoidMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_modal_alert,
        jt, jm1, jm2);
    (*s_current_env)->DeleteLocalRef(s_current_env, jt);
    (*s_current_env)->DeleteLocalRef(s_current_env, jm1);
    (*s_current_env)->DeleteLocalRef(s_current_env, jm2);
}

static int host_modal_confirm(const char *title, const char *msg,
                              const char *btn1, const char *btn2) {
    (void)btn1; (void)btn2;
    if (!s_current_env) return 0;
    jstring jt = (*s_current_env)->NewStringUTF(
        s_current_env, title ? title : "");
    jstring jm = (*s_current_env)->NewStringUTF(
        s_current_env, msg ? msg : "");
    jint res = (*s_current_env)->CallStaticIntMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_modal_confirm, jt, jm);
    (*s_current_env)->DeleteLocalRef(s_current_env, jt);
    (*s_current_env)->DeleteLocalRef(s_current_env, jm);
    return (int)res;
}

static int host_get_block_bounds(uint16_t *r1, uint16_t *c1,
                                 uint16_t *r2, uint16_t *c2) {
    if (!s_current_env) return 0;
    jintArray arr = (jintArray)(*s_current_env)->CallStaticObjectMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_get_block_bounds);
    if (!arr) return 0;
    jint *elems = (*s_current_env)->GetIntArrayElements(
        s_current_env, arr, NULL);
    if (elems) {
        if (r1) *r1 = (uint16_t)elems[0];
        if (c1) *c1 = (uint16_t)elems[1];
        if (r2) *r2 = (uint16_t)elems[2];
        if (c2) *c2 = (uint16_t)elems[3];
        (*s_current_env)->ReleaseIntArrayElements(
            s_current_env, arr, elems, JNI_ABORT);
    }
    (*s_current_env)->DeleteLocalRef(s_current_env, arr);
    return 1;
}

static const char *host_get_doc_filename(void) {
    if (!s_current_env) return "";
    jstring jstr = (*s_current_env)->CallStaticObjectMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_get_doc_filename);
    if (!jstr) return "";
    const char *chars = (*s_current_env)->GetStringUTFChars(
        s_current_env, jstr, NULL);
    if (chars) {
        strncpy(s_doc_filename, chars, sizeof(s_doc_filename) - 1);
        s_doc_filename[sizeof(s_doc_filename) - 1] = '\0';
        (*s_current_env)->ReleaseStringUTFChars(s_current_env, jstr, chars);
    } else {
        s_doc_filename[0] = '\0';
    }
    (*s_current_env)->DeleteLocalRef(s_current_env, jstr);
    return s_doc_filename;
}

static int host_save_file_dialog(char *dest, size_t max_len) {
    if (!dest || max_len == 0 || !s_current_env) return 0;
    jstring jprefill = (*s_current_env)->NewStringUTF(s_current_env, dest);
    jstring jstr = (*s_current_env)->CallStaticObjectMethod(
        s_current_env, g_cls_plugin_mgr, g_mid_host_save_file_dialog,
        jprefill);
    (*s_current_env)->DeleteLocalRef(s_current_env, jprefill);
    if (!jstr) {
        dest[0] = '\0';
        return 0;
    }
    const char *chars = (*s_current_env)->GetStringUTFChars(
        s_current_env, jstr, NULL);
    size_t len = 0;
    if (chars) {
        len = strlen(chars);
        if (len >= max_len) len = max_len - 1;
        memcpy(dest, chars, len);
        dest[len] = '\0';
        (*s_current_env)->ReleaseStringUTFChars(s_current_env, jstr, chars);
    } else {
        dest[0] = '\0';
    }
    (*s_current_env)->DeleteLocalRef(s_current_env, jstr);
    return len > 0 ? 1 : 0;
}

static const se_host_api_t s_host_api = {
    sizeof(se_host_api_t),
    SE_PLUGIN_ABI_VERSION,
    0,
    host_fetch_line,
    host_store_line,
    host_insert_line,
    host_delete_line,
    host_clear_document,
    host_get_total_lines,
    s_host_active_line_buf,
    &s_host_active_line_len,
    &s_host_cur_doc_row,
    &s_host_cur_col,
    &s_host_doc_modified,
    host_get_cursor,
    host_set_cursor,
    host_get_geometry,
    host_putc,
    host_print_str,
    host_get_key,
    host_check_key,
    host_locate,
    host_hide_cursor,
    host_show_cursor,
    host_set_status_msg,
    host_redraw_screen,
    host_render_status_bar,
    host_modal_alert,
    host_modal_confirm,
    host_get_block_bounds,
    host_get_doc_filename,
    host_save_file_dialog
};

JNIEXPORT jint JNICALL Java_se_PluginManager_nativeInit(
    JNIEnv *env, jclass cls)
{
    g_cls_plugin_mgr = (jclass)(*env)->NewGlobalRef(env, cls);
    if (!g_cls_plugin_mgr) return -1;

    g_mid_host_fetch_line = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostFetchLine",
        "(I)Ljava/lang/String;");
    g_mid_host_store_line = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostStoreLine",
        "(ILjava/lang/String;)I");
    g_mid_host_insert_line = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostInsertLine",
        "(ILjava/lang/String;)I");
    g_mid_host_delete_line = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostDeleteLine", "(I)I");
    g_mid_host_clear_doc = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostClearDocument", "()V");
    g_mid_host_get_total_lines = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostGetTotalLines", "()I");
    g_mid_host_get_cursor_row = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostGetCursorRow", "()I");
    g_mid_host_get_cursor_col = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostGetCursorCol", "()I");
    g_mid_host_set_cursor = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostSetCursor", "(II)V");
    g_mid_host_get_rows = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostGetRows", "()I");
    g_mid_host_get_cols = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostGetCols", "()I");
    g_mid_host_putc = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostPutc", "(C)V");
    g_mid_host_print_str = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostPrintStr", "(Ljava/lang/String;)V");
    g_mid_host_get_key = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostGetKey", "()I");
    g_mid_host_locate = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostLocate", "(II)V");
    g_mid_host_hide_cursor = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostHideCursor", "()V");
    g_mid_host_show_cursor = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostShowCursor", "()V");
    g_mid_host_redraw_screen = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostRedrawScreen", "()V");
    g_mid_host_render_status_bar = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostRenderStatusBar", "()V");
    g_mid_host_modal_alert = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostModalAlert",
        "(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)V");
    g_mid_host_modal_confirm = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostModalConfirm",
        "(Ljava/lang/String;Ljava/lang/String;)I");
    g_mid_host_get_block_bounds = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostGetBlockBounds", "()[I");
    g_mid_host_get_doc_filename = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostGetDocFilename", "()Ljava/lang/String;");
    g_mid_host_save_file_dialog = (*env)->GetStaticMethodID(
        env, g_cls_plugin_mgr, "hostSaveFileDialog",
        "(Ljava/lang/String;)Ljava/lang/String;");

    for (int i = 0; i < PLUGIN_MAX_SLOTS; ++i) {
        s_slots[i].active = 0;
        s_slots[i].handle = NULL;
        s_slots[i].desc = NULL;
    }
    return 0;
}

JNIEXPORT jint JNICALL Java_se_PluginManager_nativeLoadSo(
    JNIEnv *env, jclass cls, jint slot, jstring jpath)
{
    (void)cls;
    if (slot < 0 || slot >= PLUGIN_MAX_SLOTS || !jpath) return -1;

    const char *path = (*env)->GetStringUTFChars(env, jpath, NULL);
    if (!path || path[0] == '\0') {
        if (path) (*env)->ReleaseStringUTFChars(env, jpath, path);
        return -1;
    }

    dlerror();
    void *handle = dlopen(path, RTLD_NOW | RTLD_LOCAL);
    if (!handle) {
        const char *err = dlerror();
        strncpy(s_last_dl_error, err ? err : "dlopen failed",
                sizeof(s_last_dl_error) - 1);
        s_last_dl_error[sizeof(s_last_dl_error) - 1] = '\0';
        (*env)->ReleaseStringUTFChars(env, jpath, path);
        return -1;
    }

    dlerror();
    se_plugin_get_desc_fn get_desc = (se_plugin_get_desc_fn)dlsym(
        handle, SE_PLUGIN_ENTRY_SYM);
    const char *err = dlerror();
    if (err != NULL || !get_desc) {
        strncpy(s_last_dl_error, err ? err : "missing descriptor symbol",
                sizeof(s_last_dl_error) - 1);
        s_last_dl_error[sizeof(s_last_dl_error) - 1] = '\0';
        dlclose(handle);
        (*env)->ReleaseStringUTFChars(env, jpath, path);
        return -1;
    }

    const se_plugin_desc_t *desc = get_desc();
    if (!desc || desc->magic != SE_PLUGIN_MAGIC ||
        desc->abi_version != SE_PLUGIN_ABI_VERSION || !desc->execute) {
        snprintf(s_last_dl_error, sizeof(s_last_dl_error),
                 "Invalid plugin ABI or descriptor");
        dlclose(handle);
        (*env)->ReleaseStringUTFChars(env, jpath, path);
        return -1;
    }

    if (s_slots[slot].active && s_slots[slot].handle) {
        dlclose(s_slots[slot].handle);
    }
    s_slots[slot].active = 1;
    s_slots[slot].handle = handle;
    s_slots[slot].desc = desc;
    strcpy(s_slots[slot].version, "--");
    dlerror();
    se_plugin_get_ver_fn get_ver = (se_plugin_get_ver_fn)dlsym(
        handle, SE_PLUGIN_VER_SYM);
    if (dlerror() == NULL && get_ver) {
        const char *v = get_ver();
        if (v && v[0]) {
            strncpy(s_slots[slot].version, v,
                    sizeof(s_slots[slot].version) - 1);
            s_slots[slot].version[sizeof(s_slots[slot].version) - 1] = '\0';
        }
    }

    (*env)->ReleaseStringUTFChars(env, jpath, path);
    return slot;
}

JNIEXPORT void JNICALL Java_se_PluginManager_nativeUnloadSlot(
    JNIEnv *env, jclass cls, jint slot)
{
    (void)env; (void)cls;
    if (slot >= 0 && slot < PLUGIN_MAX_SLOTS && s_slots[slot].active) {
        if (s_slots[slot].handle) {
            dlclose(s_slots[slot].handle);
            s_slots[slot].handle = NULL;
        }
        s_slots[slot].desc = NULL;
        s_slots[slot].active = 0;
    }
}

JNIEXPORT jint JNICALL Java_se_PluginManager_nativeExecSlot(
    JNIEnv *env, jclass cls, jint slot, jint action)
{
    (void)cls;
    if (slot < 0 || slot >= PLUGIN_MAX_SLOTS ||
        !s_slots[slot].active || !s_slots[slot].desc) {
        return -1;
    }
    const se_plugin_desc_t *desc = s_slots[slot].desc;
    s_current_env = env;

    s_host_active_line_buf[0] = '\0';
    s_host_active_line_len = 0;
    s_host_cur_doc_row = (uint16_t)(*env)->CallStaticIntMethod(
        env, g_cls_plugin_mgr, g_mid_host_get_cursor_row);
    s_host_cur_col = (uint16_t)(*env)->CallStaticIntMethod(
        env, g_cls_plugin_mgr, g_mid_host_get_cursor_col);
    s_host_doc_modified = 0;

    s_host_active_line_len = host_fetch_line(
        s_host_cur_doc_row, s_host_active_line_buf,
        sizeof(s_host_active_line_buf));

    int res = 0;
    if (action == 0) {
        if (desc->execute) {
            res = desc->execute(&s_host_api, NULL);
        }
    } else if (action == 1) {
        if (desc->about) {
            res = desc->about(&s_host_api, NULL);
        } else {
            char title[64];
            snprintf(title, sizeof(title), "About %s", desc->name);
            host_modal_alert(title, desc->description,
                             "Native Linux Dynamic Shared Object");
        }
    } else if (action == 2) {
        if (desc->config) {
            res = desc->config(&s_host_api, NULL);
        } else {
            host_modal_alert("Configuration",
                             "This plugin has no configurable settings.",
                             "Default parameters are active.");
        }
    }

    s_current_env = NULL;
    return (jint)res;
}

JNIEXPORT jstring JNICALL Java_se_PluginManager_nativeGetSlotName(
    JNIEnv *env, jclass cls, jint slot)
{
    (void)cls;
    if (slot < 0 || slot >= PLUGIN_MAX_SLOTS ||
        !s_slots[slot].active || !s_slots[slot].desc) {
        return (*env)->NewStringUTF(env, "");
    }
    return (*env)->NewStringUTF(env, s_slots[slot].desc->name);
}

JNIEXPORT jstring JNICALL Java_se_PluginManager_nativeGetSlotVersion(
    JNIEnv *env, jclass cls, jint slot)
{
    (void)cls;
    if (slot < 0 || slot >= PLUGIN_MAX_SLOTS ||
        !s_slots[slot].active || !s_slots[slot].version[0]) {
        return (*env)->NewStringUTF(env, "--");
    }
    return (*env)->NewStringUTF(env, s_slots[slot].version);
}

JNIEXPORT jstring JNICALL Java_se_PluginManager_nativeGetSlotDesc(
    JNIEnv *env, jclass cls, jint slot)
{
    (void)cls;
    if (slot < 0 || slot >= PLUGIN_MAX_SLOTS ||
        !s_slots[slot].active || !s_slots[slot].desc) {
        return (*env)->NewStringUTF(env, "");
    }
    return (*env)->NewStringUTF(env, s_slots[slot].desc->description);
}

JNIEXPORT jint JNICALL Java_se_PluginManager_nativeGetSlotCaps(
    JNIEnv *env, jclass cls, jint slot)
{
    (void)env; (void)cls;
    if (slot < 0 || slot >= PLUGIN_MAX_SLOTS ||
        !s_slots[slot].active || !s_slots[slot].desc) {
        return 0;
    }
    return (jint)s_slots[slot].desc->capabilities;
}

JNIEXPORT jstring JNICALL Java_se_PluginManager_nativeGetActiveLineBuf(
    JNIEnv *env, jclass cls)
{
    (void)cls;
    return (*env)->NewStringUTF(env, s_host_active_line_buf);
}

JNIEXPORT jstring JNICALL Java_se_PluginManager_nativeDlError(
    JNIEnv *env, jclass cls)
{
    (void)cls;
    return (*env)->NewStringUTF(env, s_last_dl_error);
}
