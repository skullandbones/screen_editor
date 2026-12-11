// plugin.go - Dynamic Shared Object (.so) Plugin Architecture for Go SE.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Conforms strictly to 64-bit System V C ABI Contract (se_plugin_abi.h).

package main

/*
#cgo CFLAGS: -I${SRCDIR}/../../../../src/include
#cgo LDFLAGS: -ldl
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <se_plugin_abi.h>

// Global C buffers and workspace pointers conforming to se_host_api_t
static char     s_host_active_line_buf[1024];
static uint16_t s_host_active_line_len = 0;
static uint16_t s_host_cur_doc_row     = 0;
static uint16_t s_host_cur_col         = 0;
static uint8_t  s_host_doc_modified    = 0;
static char     s_host_doc_filename[256];

// Forward declarations of exported Go bridge functions
extern uint16_t goHostFetchLine(uint16_t row, char *dest, size_t max_len);
extern int      goHostStoreLine(uint16_t row, char *src);
extern int      goHostInsertLine(uint16_t row, char *src);
extern int      goHostDeleteLine(uint16_t row);
extern void     goHostClearDocument(void);
extern uint16_t goHostGetTotalLines(void);
extern void     goHostGetCursor(uint16_t *row, uint16_t *col);
extern void     goHostSetCursor(uint16_t row, uint16_t col);
extern void     goHostGetGeometry(uint8_t *rows, uint8_t *cols);
extern void     goHostPutc(char c);
extern void     goHostPrintStr(char *str);
extern int      goHostGetKey(void);
extern int      goHostCheckKey(void);
extern void     goHostLocate(uint8_t row, uint8_t col);
extern void     goHostHideCursor(void);
extern void     goHostShowCursor(void);
extern void     goHostSetStatusMsg(char *msg);
extern void     goHostRedrawScreen(void);
extern void     goHostRenderStatusBar(void);
extern void     goHostModalAlert(char *title, char *msg1, char *msg2);
extern int      goHostModalConfirm(char *title, char *msg,
                                   char *btn1, char *btn2);
extern int      goHostGetBlockBounds(uint16_t *r1, uint16_t *c1,
                                     uint16_t *r2, uint16_t *c2);
extern char    *goHostGetDocFilename(void);
extern int      goHostSaveFileDialog(char *dest, size_t max_len);

// C Trampoline wrappers bridging se_host_api_t signatures to Go exports
static uint16_t c_host_fetch_line(uint16_t row, char *dest, size_t max_len) {
    return goHostFetchLine(row, dest, max_len);
}
static int c_host_store_line(uint16_t row, const char *src) {
    return goHostStoreLine(row, (char*)src);
}
static int c_host_insert_line(uint16_t row, const char *src) {
    return goHostInsertLine(row, (char*)src);
}
static int c_host_delete_line(uint16_t row) {
    return goHostDeleteLine(row);
}
static void c_host_clear_document(void) {
    goHostClearDocument();
}
static uint16_t c_host_get_total_lines(void) {
    return goHostGetTotalLines();
}
static void c_host_get_cursor(uint16_t *row, uint16_t *col) {
    goHostGetCursor(row, col);
}
static void c_host_set_cursor(uint16_t row, uint16_t col) {
    goHostSetCursor(row, col);
}
static void c_host_get_geometry(uint8_t *rows, uint8_t *cols) {
    goHostGetGeometry(rows, cols);
}
static void c_host_putc(char c) {
    goHostPutc(c);
}
static void c_host_print_str(const char *str) {
    goHostPrintStr((char*)str);
}
static int c_host_get_key(void) {
    return goHostGetKey();
}
static int c_host_check_key(void) {
    return goHostCheckKey();
}
static void c_host_locate(uint8_t row, uint8_t col) {
    goHostLocate(row, col);
}
static void c_host_hide_cursor(void) {
    goHostHideCursor();
}
static void c_host_show_cursor(void) {
    goHostShowCursor();
}
static void c_host_set_status_msg(const char *msg) {
    goHostSetStatusMsg((char*)msg);
}
static void c_host_redraw_screen(void) {
    goHostRedrawScreen();
}
static void c_host_render_status_bar(void) {
    goHostRenderStatusBar();
}
static void c_host_modal_alert(const char *title, const char *msg1,
                               const char *msg2) {
    goHostModalAlert((char*)title, (char*)msg1, (char*)msg2);
}
static int c_host_modal_confirm(const char *title, const char *msg,
                                const char *btn1, const char *btn2) {
    return goHostModalConfirm((char*)title, (char*)msg,
                              (char*)btn1, (char*)btn2);
}
static int c_host_get_block_bounds(uint16_t *r1, uint16_t *c1,
                                   uint16_t *r2, uint16_t *c2) {
    return goHostGetBlockBounds(r1, c1, r2, c2);
}
static const char *c_host_get_doc_filename(void) {
    return (const char*)goHostGetDocFilename();
}
static int c_host_save_file_dialog(char *dest, size_t max_len) {
    return goHostSaveFileDialog(dest, max_len);
}

// Static Host API dispatch table instance
static se_host_api_t s_host_api = {
    sizeof(se_host_api_t),
    SE_PLUGIN_ABI_VERSION,
    0,
    c_host_fetch_line,
    c_host_store_line,
    c_host_insert_line,
    c_host_delete_line,
    c_host_clear_document,
    c_host_get_total_lines,
    s_host_active_line_buf,
    &s_host_active_line_len,
    &s_host_cur_doc_row,
    &s_host_cur_col,
    &s_host_doc_modified,
    c_host_get_cursor,
    c_host_set_cursor,
    c_host_get_geometry,
    c_host_putc,
    c_host_print_str,
    c_host_get_key,
    c_host_check_key,
    c_host_locate,
    c_host_hide_cursor,
    c_host_show_cursor,
    c_host_set_status_msg,
    c_host_redraw_screen,
    c_host_render_status_bar,
    c_host_modal_alert,
    c_host_modal_confirm,
    c_host_get_block_bounds,
    c_host_get_doc_filename,
    c_host_save_file_dialog
};

static void *c_dlopen(const char *filename) {
    return dlopen(filename, RTLD_NOW | RTLD_LOCAL);
}

static void *c_dlsym(void *handle, const char *symbol) {
    return dlsym(handle, symbol);
}

static int c_dlclose(void *handle) {
    return dlclose(handle);
}

static const char *c_dlerror(void) {
    return dlerror();
}

static const se_plugin_desc_t *c_call_get_desc(void *fn_ptr) {
    se_plugin_get_desc_fn fn = (se_plugin_get_desc_fn)fn_ptr;
    return fn();
}

static const char *c_call_get_ver(void *fn_ptr) {
    se_plugin_get_ver_fn fn = (se_plugin_get_ver_fn)fn_ptr;
    return fn ? fn() : NULL;
}

static int c_call_execute(const se_plugin_desc_t *desc) {
    if (desc && desc->execute) {
        return desc->execute(&s_host_api, NULL);
    }
    return SE_PLUGIN_ERR;
}

static int c_call_about(const se_plugin_desc_t *desc) {
    if (desc && desc->about) {
        return desc->about(&s_host_api, NULL);
    }
    return SE_PLUGIN_ERR;
}

static int c_call_config(const se_plugin_desc_t *desc) {
    if (desc && desc->config) {
        return desc->config(&s_host_api, NULL);
    }
    return SE_PLUGIN_ERR;
}

static void c_set_doc_filename(const char *name) {
    if (name) {
        strncpy(s_host_doc_filename, name, sizeof(s_host_doc_filename) - 1);
        s_host_doc_filename[sizeof(s_host_doc_filename) - 1] = '\0';
    } else {
        s_host_doc_filename[0] = '\0';
    }
}

static const char *c_get_doc_filename(void) {
    return s_host_doc_filename;
}

static void c_sync_to_host(const char *active_buf, uint16_t len,
                           uint16_t row, uint16_t col, uint8_t mod) {
    if (active_buf && len > 0) {
        if (len >= sizeof(s_host_active_line_buf)) {
            len = sizeof(s_host_active_line_buf) - 1;
        }
        memcpy(s_host_active_line_buf, active_buf, len);
        s_host_active_line_buf[len] = '\0';
        s_host_active_line_len = len;
    } else {
        s_host_active_line_buf[0] = '\0';
        s_host_active_line_len = 0;
    }
    s_host_cur_doc_row = row;
    s_host_cur_col = col;
    s_host_doc_modified = mod;
}

static uint16_t c_get_host_active_len(void) {
    return s_host_active_line_len;
}

static const char *c_get_host_active_buf(void) {
    return s_host_active_line_buf;
}

static uint8_t c_get_host_doc_modified(void) {
    return s_host_doc_modified;
}
*/
import "C"

import (
	"bufio"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"unsafe"
)

const (
	plugCtxEditor    = 0
	plugCtxSplash    = 1
	plugCtxConfig    = 2
	plugCtxMemInfo   = 3
	plugCtxPluginMgr = 4
	plugCtxHelp      = 5
)

type pluginSlot struct {
	active    bool
	isBuiltin bool
	name      string
	version   string
	descText  string
	soPath    string
	handle    unsafe.Pointer
	cDesc     *C.se_plugin_desc_t
	caps      uint16
	fileSize  int64
}

const pluginMaxSlots = 16

var (
	gPluginSlots      [pluginMaxSlots]pluginSlot
	gPluginSearchPath = "plugins:./plugins:."
	gPluginAutoProbe  = false
)

//export goHostFetchLine
func goHostFetchLine(
	row C.uint16_t,
	dest *C.char,
	maxLen C.size_t,
) C.uint16_t {
	if dest == nil || maxLen == 0 {
		return 0
	}
	r := int(row)
	tot := getTotalLines()
	if r >= tot {
		*dest = 0
		return 0
	}
	bytes := getLineBytes(r)
	copyLen := len(bytes)
	limit := int(maxLen) - 1
	if copyLen > limit {
		copyLen = limit
	}
	destSlice := unsafe.Slice((*byte)(unsafe.Pointer(dest)), maxLen)
	copy(destSlice[:copyLen], bytes[:copyLen])
	destSlice[copyLen] = 0
	return C.uint16_t(copyLen)
}

//export goHostStoreLine
func goHostStoreLine(row C.uint16_t, src *C.char) C.int {
	r := int(row)
	if r >= getTotalLines() {
		return -1
	}
	var data []byte
	if src != nil {
		data = []byte(C.GoString(src))
	}
	setLineBytes(r, data)
	gBuf.mu.Lock()
	gBuf.fileModified = 1
	gBuf.mu.Unlock()
	return 0
}

//export goHostInsertLine
func goHostInsertLine(row C.uint16_t, src *C.char) C.int {
	r := int(row)
	var data []byte
	if src != nil {
		data = []byte(C.GoString(src))
	}
	if insertLineAt(r, data) != 0 {
		return -1
	}
	gBuf.mu.Lock()
	if gBuf.curRow >= r {
		gBuf.curRow++
	}
	gBuf.fileModified = 1
	gBuf.mu.Unlock()
	return 0
}

//export goHostDeleteLine
func goHostDeleteLine(row C.uint16_t) C.int {
	r := int(row)
	if deleteLineAt(r) != 0 {
		return -1
	}
	gBuf.mu.Lock()
	tot := len(gBuf.lines)
	if gBuf.curRow >= tot {
		if tot > 0 {
			gBuf.curRow = tot - 1
		} else {
			gBuf.curRow = 0
		}
	}
	gBuf.fileModified = 1
	cr := gBuf.curRow
	gBuf.mu.Unlock()
	unpackLine(cr)
	return 0
}

//export goHostClearDocument
func goHostClearDocument() {
	bufferResetEmpty()
}

//export goHostGetTotalLines
func goHostGetTotalLines() C.uint16_t {
	return C.uint16_t(getTotalLines())
}

//export goHostGetCursor
func goHostGetCursor(row *C.uint16_t, col *C.uint16_t) {
	r, c := getCurPos()
	if row != nil {
		*row = C.uint16_t(r)
	}
	if col != nil {
		*col = C.uint16_t(c)
	}
}

//export goHostSetCursor
func goHostSetCursor(row C.uint16_t, col C.uint16_t) {
	r := int(row)
	tot := getTotalLines()
	if r >= tot && tot > 0 {
		r = tot - 1
	}
	cr, _ := getCurPos()
	packLine(cr)
	setCurPos(r, int(col))
	unpackLine(r)
}

//export goHostGetGeometry
func goHostGetGeometry(rows *C.uint8_t, cols *C.uint8_t) {
	r, c := getActiveDims()
	if rows != nil {
		*rows = C.uint8_t(r)
	}
	if cols != nil {
		*cols = C.uint8_t(c)
	}
}

//export goHostPutc
func goHostPutc(c C.char) {
	halConsolePutc(byte(c))
}

//export goHostPrintStr
func goHostPrintStr(str *C.char) {
	if str != nil {
		halConsolePuts(C.GoString(str))
	}
}

//export goHostGetKey
func goHostGetKey() C.int {
	k := halKeyboardGetKey()
	if k == 0 {
		return 0
	}
	switch k {
	case keyUp:
		return 256
	case keyDown:
		return 257
	case keyLeft:
		return 258
	case keyRight:
		return 259
	case keyHome:
		return 260
	case keyEnd:
		return 261
	case keyPgUp:
		return 262
	case keyPgDn:
		return 263
	case keyIns:
		return 264
	case keyDel:
		return 127
	default:
		return C.int(k)
	}
}

//export goHostCheckKey
func goHostCheckKey() C.int {
	return C.int(halKeyboardCheckKey())
}

//export goHostLocate
func goHostLocate(row C.uint8_t, col C.uint8_t) {
	halConsoleLocate(uint8(row), uint8(col))
}

//export goHostHideCursor
func goHostHideCursor() {
	halConsoleSetCursorVis(0)
}

//export goHostShowCursor
func goHostShowCursor() {
	halConsoleSetCursorVis(1)
}

//export goHostSetStatusMsg
func goHostSetStatusMsg(msg *C.char) {
	_ = msg
}

//export goHostRedrawScreen
func goHostRedrawScreen() {
	clearScreen()
	renderAllLines()
	halConsoleFlush()
}

//export goHostRenderStatusBar
func goHostRenderStatusBar() {
	renderStatusBar()
	halConsoleFlush()
}

//export goHostModalAlert
func goHostModalAlert(title *C.char, msg1 *C.char, msg2 *C.char) {
	t := ""
	if title != nil {
		t = C.GoString(title)
	}
	m1 := ""
	if msg1 != nil {
		m1 = C.GoString(msg1)
	}
	m2 := ""
	if msg2 != nil {
		m2 = C.GoString(msg2)
	}
	modalAlert(t, m1, m2)
}

//export goHostModalConfirm
func goHostModalConfirm(
	title *C.char,
	msg *C.char,
	btn1 *C.char,
	btn2 *C.char,
) C.int {
	t := ""
	if title != nil {
		t = C.GoString(title)
	}
	m := ""
	if msg != nil {
		m = C.GoString(msg)
	}
	b1 := ""
	if btn1 != nil {
		b1 = C.GoString(btn1)
	}
	if modalConfirm(t, m, b1) == modalResYes {
		return 1
	}
	return 0
}

//export goHostGetBlockBounds
func goHostGetBlockBounds(
	r1 *C.uint16_t,
	c1 *C.uint16_t,
	r2 *C.uint16_t,
	c2 *C.uint16_t,
) C.int {
	if getBlockMode() == blockModeOff {
		return 0
	}
	sr, sc, er, ec := getNormBounds()
	if r1 != nil {
		*r1 = C.uint16_t(sr)
	}
	if c1 != nil {
		*c1 = C.uint16_t(sc)
	}
	if r2 != nil {
		*r2 = C.uint16_t(er)
	}
	if c2 != nil {
		*c2 = C.uint16_t(ec)
	}
	return 1
}

//export goHostGetDocFilename
func goHostGetDocFilename() *C.char {
	gBuf.mu.Lock()
	fn := gBuf.currentFilename
	gBuf.mu.Unlock()
	cName := C.CString(fn)
	C.c_set_doc_filename(cName)
	C.free(unsafe.Pointer(cName))
	return C.c_get_doc_filename()
}

//export goHostSaveFileDialog
func goHostSaveFileDialog(dest *C.char, maxLen C.size_t) C.int {
	if dest == nil || maxLen == 0 {
		return 0
	}
	prefill := C.GoString(dest)
	fname := uiBrowserSaveDialogPrefill(prefill)
	if fname == "" {
		*dest = 0
		return 0
	}
	bytes := []byte(fname)
	copyLen := len(bytes)
	limit := int(maxLen) - 1
	if copyLen > limit {
		copyLen = limit
	}
	destSlice := unsafe.Slice((*byte)(unsafe.Pointer(dest)), maxLen)
	copy(destSlice[:copyLen], bytes[:copyLen])
	destSlice[copyLen] = 0
	return 1
}

func pluginInitRegistry() {
	for i := 0; i < pluginMaxSlots; i++ {
		gPluginSlots[i] = pluginSlot{}
	}
}

func pluginLoadSoIntoSlot(slot int, soPath string) int {
	if slot < 0 || slot >= pluginMaxSlots || soPath == "" {
		return -1
	}
	cPath := C.CString(soPath)
	defer C.free(unsafe.Pointer(cPath))

	C.c_dlerror()
	handle := C.c_dlopen(cPath)
	if handle == nil {
		return -1
	}

	C.c_dlerror()
	cSym := C.CString("se_plugin_get_descriptor")
	defer C.free(unsafe.Pointer(cSym))

	entryFn := C.c_dlsym(handle, cSym)
	if entryFn == nil {
		C.c_dlclose(handle)
		return -1
	}

	desc := C.c_call_get_desc(entryFn)
	if desc == nil ||
		desc.magic != C.SE_PLUGIN_MAGIC ||
		desc.abi_version != C.SE_PLUGIN_ABI_VERSION ||
		desc.execute == nil {
		C.c_dlclose(handle)
		return -1
	}

	if gPluginSlots[slot].active && gPluginSlots[slot].handle != nil {
		C.c_dlclose(gPluginSlots[slot].handle)
	}

	name := C.GoString(&desc.name[0])
	descText := C.GoString(&desc.description[0])

	verStr := "--"
	C.c_dlerror()
	cVerSym := C.CString("se_plugin_get_version")
	defer C.free(unsafe.Pointer(cVerSym))
	verFn := C.c_dlsym(handle, cVerSym)
	if verFn != nil {
		if cVer := C.c_call_get_ver(verFn); cVer != nil {
			if s := C.GoString(cVer); s != "" {
				verStr = s
			}
		}
	}

	var fSize int64
	if fi, err := os.Stat(soPath); err == nil {
		fSize = fi.Size()
	}

	gPluginSlots[slot] = pluginSlot{
		active:    true,
		isBuiltin: false,
		name:      name,
		version:   verStr,
		descText:  descText,
		soPath:    soPath,
		handle:    handle,
		cDesc:     desc,
		caps:      uint16(desc.capabilities),
		fileSize:  fSize,
	}
	return slot
}

func pluginLoadByName(filename string) int {
	if filename == "" {
		return -1
	}
	for i := 0; i < pluginMaxSlots; i++ {
		if gPluginSlots[i].active &&
			strings.EqualFold(gPluginSlots[i].name, filename) {
			return i
		}
	}
	base := filename
	if dot := strings.LastIndexByte(base, '.'); dot >= 0 {
		base = base[:dot]
	}
	baseLower := strings.ToLower(base)

	candidates := []string{
		filename,
		"plugins/" + baseLower + ".so",
		"./" + baseLower + ".so",
		"plugins/" + base + ".so",
		"./" + base + ".so",
	}
	for _, cand := range candidates {
		if strings.HasSuffix(cand, ".so") {
			if _, err := os.Stat(cand); err == nil {
				for s := 0; s < pluginMaxSlots; s++ {
					if !gPluginSlots[s].active {
						return pluginLoadSoIntoSlot(
							s, cand,
						)
					}
				}
			}
		}
	}
	return -1
}

func resolveSoPath(name string) string {
	if name == "" {
		return ""
	}
	if strings.ContainsRune(name, '/') {
		if _, err := os.Stat(name); err == nil {
			return name
		}
		return ""
	}

	base := name
	dot := strings.LastIndexByte(base, '.')
	if dot >= 0 {
		base = base[:dot]
	}
	baseLower := strings.ToLower(base)

	dirs := strings.Split(gPluginSearchPath, ":")
	for _, d := range dirs {
		dir := strings.TrimSpace(d)
		if dir == "" {
			continue
		}
		if strings.HasSuffix(name, ".so") {
			p := filepath.Join(dir, name)
			if _, err := os.Stat(p); err == nil {
				return p
			}
		}
		p := filepath.Join(dir, baseLower+".so")
		if _, err := os.Stat(p); err == nil {
			return p
		}
	}
	return ""
}

func savePluginCfg() bool {
	cfgPath := "plugins/PLUGIN.CFG"
	if _, err := os.Stat("plugins"); os.IsNotExist(err) {
		cfgPath = "PLUGIN.CFG"
	}

	f, err := os.Create(cfgPath)
	if err != nil {
		f, err = os.Create("PLUGIN.CFG")
		if err != nil {
			return false
		}
	}
	defer f.Close()

	w := bufio.NewWriter(f)
	fmt.Fprintln(w, "# Linux Screen Editor (SE) Plugin Configuration")
	fmt.Fprintf(w, "SEARCH_PATH=%s\n", gPluginSearchPath)
	probeVal := 0
	if gPluginAutoProbe {
		probeVal = 1
	}
	fmt.Fprintf(w, "AUTO_PROBE=%d\n\n", probeVal)

	for i := 0; i < pluginMaxSlots; i++ {
		if gPluginSlots[i].active && gPluginSlots[i].soPath != "" {
			fname := filepath.Base(gPluginSlots[i].soPath)
			fmt.Fprintf(w, "SLOT%d=%s\n", i, fname)
		} else {
			fmt.Fprintf(w, "SLOT%d=\n", i)
		}
	}
	w.Flush()
	return true
}

func pluginAutoloadMgr() {
	cfgPaths := []string{"plugins/PLUGIN.CFG", "PLUGIN.CFG"}
	foundCfg := false
	for _, cp := range cfgPaths {
		f, err := os.Open(cp)
		if err != nil {
			continue
		}
		foundCfg = true
		scanner := bufio.NewScanner(f)
		for scanner.Scan() {
			line := strings.TrimSpace(scanner.Text())
			if strings.HasPrefix(line, "#") ||
				strings.HasPrefix(line, ";") ||
				line == "" {
				continue
			}
			if strings.HasPrefix(line, "SEARCH_PATH=") {
				sp := strings.TrimSpace(line[12:])
				if sp == "default" || sp == "" {
					sp = "plugins:./plugins:."
				}
				gPluginSearchPath = sp
				continue
			}
			if strings.HasPrefix(line, "AUTO_PROBE=") {
				v := strings.TrimSpace(line[11:])
				gPluginAutoProbe = (v == "1" ||
					v == "y" || v == "Y")
				continue
			}
			if strings.HasPrefix(line, "SLOT") {
				rest := line[4:]
				eq := strings.IndexByte(rest, '=')
				if eq < 1 || eq > 2 {
					continue
				}
				slot := 0
				valid := true
				for j := 0; j < eq; j++ {
					c := rest[j]
					if c < '0' || c > '9' {
						valid = false
						break
					}
					slot = slot*10 + int(c-'0')
				}
				if !valid || slot >= pluginMaxSlots {
					continue
				}
				val := rest[eq+1:]
				if ci := strings.IndexByte(val, ','); ci >= 0 {
					val = val[:ci]
				}
				val = strings.TrimSpace(val)
				if val == "" {
					continue
				}
				if p := resolveSoPath(val); p != "" {
					pluginLoadSoIntoSlot(slot, p)
				}
			}
		}
		f.Close()
		break
	}

	if !foundCfg {
		return
	}

	if gPluginAutoProbe {
		if !gPluginSlots[0].active {
			if p := resolveSoPath("wordcnt.so"); p != "" {
				pluginLoadSoIntoSlot(0, p)
			}
		}
		if !gPluginSlots[1].active {
			if p := resolveSoPath("rot13.so"); p != "" {
				pluginLoadSoIntoSlot(1, p)
			}
		}
		if !gPluginSlots[2].active {
			if p := resolveSoPath("beautify.so"); p != "" {
				pluginLoadSoIntoSlot(2, p)
			}
		}
		if !gPluginSlots[3].active {
			if p := resolveSoPath("markdown.so"); p != "" {
				pluginLoadSoIntoSlot(3, p)
			}
		}
	}
}

func pluginUnloadSlot(slot int) {
	if slot < 0 || slot >= pluginMaxSlots || !gPluginSlots[slot].active {
		return
	}
	if gPluginSlots[slot].handle != nil {
		C.c_dlclose(gPluginSlots[slot].handle)
	}
	gPluginSlots[slot] = pluginSlot{}
}

func pluginCleanup() {
	for i := 0; i < pluginMaxSlots; i++ {
		if !gPluginSlots[i].isBuiltin {
			pluginUnloadSlot(i)
		}
	}
}

func pluginExecSlot(slot int, action int) int {
	if slot < 0 || slot >= pluginMaxSlots || !gPluginSlots[slot].active {
		return -1
	}

	slotEntry := gPluginSlots[slot]
	if slotEntry.isBuiltin {
		if action == 0 {
			if slot == 2 {
				beautifyAssemblyBuffer()
				return 2
			}
		} else if action == 1 {
			if slot == 1 {
				modalAlert(
					"About ROT13",
					"ROT13 alphabetical shift cipher",
					"Built-in Screen Editor Plugin",
				)
			} else if slot == 2 {
				modalAlert(
					"About BEAUTIFY",
					"Z80 assembly code formatter",
					"Built-in Screen Editor Plugin",
				)
			}
			return 0
		} else if action == 2 {
			modalAlert("Configuration",
				"This plugin has no configurable settings.",
				"Default parameters are active.")
			return 0
		}
		return 0
	}

	if slotEntry.cDesc == nil {
		return -1
	}

	cr, cc := getCurPos()
	packLine(cr)
	unpackLine(cr)

	gBuf.mu.Lock()
	actLen := len(gBuf.activeLineBuf)
	var cActBuf *C.char
	if actLen > 0 {
		cActBuf = (*C.char)(unsafe.Pointer(&gBuf.activeLineBuf[0]))
	}
	fmod := gBuf.fileModified
	curFn := gBuf.currentFilename
	gBuf.mu.Unlock()

	C.c_sync_to_host(
		cActBuf,
		C.uint16_t(actLen),
		C.uint16_t(cr),
		C.uint16_t(cc),
		C.uint8_t(fmod),
	)
	cFn := C.CString(curFn)
	C.c_set_doc_filename(cFn)
	C.free(unsafe.Pointer(cFn))

	res := 0
	if action == 0 {
		res = int(C.c_call_execute(slotEntry.cDesc))
	} else if action == 1 {
		if slotEntry.cDesc.about != nil {
			res = int(C.c_call_about(slotEntry.cDesc))
		} else {
			modalAlert("About "+slotEntry.name, slotEntry.descText,
				"Native Linux Dynamic Shared Object")
		}
	} else if action == 2 {
		if slotEntry.cDesc.config != nil {
			res = int(C.c_call_config(slotEntry.cDesc))
		} else {
			modalAlert("Configuration",
				"This plugin has no configurable settings.",
				"Default parameters are active.")
		}
	}

	if res == int(C.SE_PLUGIN_LINE_MOD) {
		newLen := int(C.c_get_host_active_len())
		cBuf := C.c_get_host_active_buf()
		gBuf.mu.Lock()
		gBuf.activeLineBuf = make([]byte, newLen)
		if newLen > 0 {
			copy(
				gBuf.activeLineBuf,
				C.GoBytes(unsafe.Pointer(cBuf), C.int(newLen)),
			)
		}
		gBuf.activeLineDirty = 1
		gBuf.fileModified = 1
		row := gBuf.curRow
		gBuf.mu.Unlock()
		packLine(row)
		renderAllLines()
		renderStatusBar()
	} else if res == int(C.SE_PLUGIN_DOC_MOD) {
		gBuf.mu.Lock()
		gBuf.fileModified = 1
		row := gBuf.curRow
		gBuf.mu.Unlock()
		packLine(row)
		unpackLine(row)
		clearScreen()
		renderAllLines()
		renderStatusBar()
	} else if C.c_get_host_doc_modified() != 0 {
		gBuf.mu.Lock()
		gBuf.fileModified = 1
		gBuf.mu.Unlock()
	}
	return res
}

func showPluginPalette() {
	ctx := plugCtxEditor
	if getIsSplashScreen() != 0 {
		ctx = plugCtxSplash
	}
	showPluginPaletteCtx(ctx)
}

func showPluginPaletteCtx(ctx int) {
	var activeIndices []int
	for i := 0; i < pluginMaxSlots; i++ {
		if gPluginSlots[i].active {
			activeIndices = append(activeIndices, i)
		}
	}

	if len(activeIndices) == 0 {
		modalAlert("Plugin Palette", "No plugins are currently loaded.",
			"Use Ctrl+Z to load dynamic plugins.")
		return
	}

	activeRows, activeCols := getActiveDims()
	maxVis := 8
	if activeRows >= 32 {
		maxVis = pluginMaxSlots
	}
	visRows := len(activeIndices)
	if visRows > maxVis {
		visRows = maxVis
	}
	width := uint8(50)
	height := uint8(visRows + 6)
	top := uint8(1)
	if activeRows > height {
		top = ((activeRows - height) / 2) + 1
	}
	left := uint8(1)
	if activeCols > width {
		left = ((activeCols - width) / 2) + 1
	}

	title := "          All Available Installed Plugins       "
	switch ctx {
	case plugCtxEditor:
		title = "        Plugins for Editor (Run Plugin)         "
	case plugCtxSplash:
		title = "          All Available Installed Plugins       "
	case plugCtxConfig:
		title = "       Plugins with Configurable Settings       "
	case plugCtxMemInfo:
		title = "        Plugins with Far RAM Memory Usage       "
	case plugCtxPluginMgr:
		title = "            Installed Plugin Catalog            "
	case plugCtxHelp:
		title = "       Plugins with Embedded Documentation      "
	}

	sel := 0
	scrollTop := 0
	halConsoleSetCursorVis(0)

	for {
		if sel < scrollTop {
			scrollTop = sel
		} else if sel >= scrollTop+visRows {
			scrollTop = sel - visRows + 1
		}

		modalDrawFrame(top, left, width, height, title)

		for row := 0; row < visRows; row++ {
			idx := scrollTop + row
			slotIdx := activeIndices[idx]
			marker := ' '
			if idx == sel {
				marker = '>'
			}
			name := gPluginSlots[slotIdx].name
			desc := gPluginSlots[slotIdx].descText
			lineStr := fmt.Sprintf(
				"%c[%02d] %-12.12s%-30.30s",
				marker, slotIdx, name, desc,
			)
			modalDrawRowLeft(top+3+uint8(row), left, width, lineStr)
		}

		visCnt := uint8(visRows)
		modalDrawHorizBorder(top+3+visCnt, left, width)
		modalDrawRowCentered(
			top+4+visCnt, left, width,
			" [Up]   [Down]=Select  [Enter]=Exec  [ESC]=Exit ",
		)
		halConsoleFlush()

		k := halKeyboardWaitKey()
		if k == 0 {
			continue
		}
		if k == keyEsc || k == keyCtrlP || k == 'q' || k == 'Q' {
			if getIsSplashScreen() == 0 {
				halConsoleSetCursorVis(1)
				renderAllLines()
			}
			return
		}
		if k == keyUp {
			if sel > 0 {
				sel--
			} else {
				sel = len(activeIndices) - 1
			}
			continue
		}
		if k == keyDown || k == keyTab {
			sel = (sel + 1) % len(activeIndices)
			continue
		}
		if k >= '0' && k <= '9' {
			targetSlot := int(k - '0')
			found := false
			for i, idx := range activeIndices {
				if idx == targetSlot {
					sel = i
					found = true
					break
				}
			}
			if found {
				break
			}
		}
		if k == keyEnter {
			break
		}
	}

	for halKeyboardCheckKey() != 0 {
		dk := halKeyboardGetKey()
		if dk != 13 && dk != 10 && dk != keyEnter && dk > 0 {
			break
		}
	}

	if getIsSplashScreen() == 0 {
		halConsoleSetCursorVis(1)
	}
	slotToExec := activeIndices[sel]
	res := pluginExecSlot(slotToExec, 0)
	if res == keyCtrlQ || res == 17 {
		if modalConfirmSaveChanges() != modalResCancel {
			setExitFlag(1)
		}
	}
	halConsoleClear()
	if getIsSplashScreen() == 0 {
		halConsoleSetCursorVis(1)
		renderAllLines()
	}
}

func modalPromptText(title, prompt string, maxLen int) string {
	activeRows, activeCols := getActiveDims()
	width := uint8(50)
	height := uint8(7)
	top := uint8(1)
	if activeRows > height {
		top = ((activeRows - height) / 2) + 1
	}
	left := uint8(1)
	if activeCols > width {
		left = ((activeCols - width) / 2) + 1
	}
	fieldLen := 30
	buf := make([]byte, 0, maxLen)
	cursorPos := 0
	inputLeft := left + uint8((int(width)-(fieldLen+4))/2)

	halConsoleSetCursorVis(0)
	for {
		modalDrawFrame(top, left, width, height, title)
		if prompt != "" {
			modalDrawRowCentered(top+3, left, width, prompt)
		}
		modalDrawRowCentered(
			top+5, left, width,
			"[Enter]=Confirm      [ESC]=Cancel",
		)

		halConsoleLocate(top+4, inputLeft)
		halConsolePuts("[ ")
		halConsoleSetAttr(attrInverse)
		disp := buf
		if len(disp) > fieldLen {
			disp = disp[len(disp)-fieldLen:]
		}
		for i := 0; i < fieldLen; i++ {
			if i < len(disp) {
				halConsolePutc(disp[i])
			} else {
				halConsolePutc(' ')
			}
		}
		halConsoleSetAttr(attrNormal)
		halConsolePuts(" ]")

		cOffset := cursorPos
		if len(buf) > fieldLen {
			cOffset = fieldLen
		}
		halConsoleLocate(top+4, inputLeft+2+uint8(cOffset))
		halConsoleSetCursorVis(1)
		halConsoleFlush()

		k := halKeyboardWaitKey()
		if k == 0 {
			continue
		}
		if k == keyEnter {
			halConsoleSetCursorVis(0)
			return string(buf)
		}
		if k == keyEsc {
			halConsoleSetCursorVis(0)
			return ""
		}
		if k == keyLeft {
			if cursorPos > 0 {
				cursorPos--
			}
		} else if k == keyRight {
			if cursorPos < len(buf) {
				cursorPos++
			}
		} else if k == keyHome || k == keyCtrlA {
			cursorPos = 0
		} else if k == keyEnd || k == keyCtrlE {
			cursorPos = len(buf)
		} else if k == keyBs || k == keyBsAlt {
			if cursorPos > 0 {
				buf = append(
					buf[:cursorPos-1],
					buf[cursorPos:]...,
				)
				cursorPos--
			}
		} else if k == keyDel || k == keyCtrlD {
			if cursorPos < len(buf) {
				buf = append(
					buf[:cursorPos],
					buf[cursorPos+1:]...,
				)
			}
		} else if k >= 32 && k <= 126 && len(buf) < maxLen {
			tail := append([]byte{k}, buf[cursorPos:]...)
			buf = append(buf[:cursorPos], tail...)
			cursorPos++
		}
	}
}

func pluginManagerUI() {
	prevSplash := getIsSplashScreen()
	setIsSplashScreen(1)
	selected := 0
	scrollTop := 0

	halConsoleSetCursorVis(0)

	for {
		activeRows, _ := getActiveDims()
		visRows := 8
		if activeRows >= 32 {
			visRows = pluginMaxSlots
		}
		if visRows >= pluginMaxSlots {
			scrollTop = 0
		} else if selected < scrollTop {
			scrollTop = selected
		} else if selected >= scrollTop+visRows {
			scrollTop = selected - visRows + 1
		}

		activeCount := 0
		for i := 0; i < pluginMaxSlots; i++ {
			if gPluginSlots[i].active {
				activeCount++
			}
		}

		spDisp := gPluginSearchPath
		if len(spDisp) > 32 {
			spDisp = spDisp[:32]
		}

		lines := make([]string, 8+visRows)
		lines[0] = "              SE - Plugin Manager " +
			"(64-Bit Dynamic Shared Objects)"
		lines[1] = ""
		lines[2] = fmt.Sprintf(
			"   Search: [%-32.32s]               Loaded: [%d/16]",
			spDisp, activeCount,
		)
		lines[3] = ""
		lines[4] = "  Slot  Plugin Name  Ver    " +
			"Type Size    Exec Mode  " +
			"Capabilities  Status  "
		lines[5] = "  -----+------------+------+" +
			"----+-------+----------+" +
			"-------------+--------"

		for row := 0; row < visRows; row++ {
			i := scrollTop + row
			marker := ' '
			if i == selected {
				marker = '>'
			}
			if gPluginSlots[i].active {
				nameStr := gPluginSlots[i].name
				verStr := gPluginSlots[i].version
				if verStr == "" {
					verStr = "--"
				}
				typeStr := "SO"
				modeStr := "SHARED LIB"
				if gPluginSlots[i].isBuiltin {
					typeStr = "BLTN"
					modeStr = "BUILTIN"
				}
				sizeStr := "--"
				if gPluginSlots[i].fileSize > 0 {
					sizeStr = fmt.Sprintf(
						"%dB",
						gPluginSlots[i].fileSize,
					)
				}
				capStr := "Standard"
				caps := gPluginSlots[i].caps
				if (caps&0x0004) != 0 && (caps&0x0008) != 0 {
					capStr = "Doc, Modal"
				} else if (caps & 0x0004) != 0 {
					capStr = "Doc Mutate"
				} else if (caps & 0x0008) != 0 {
					capStr = "Modal UI"
				} else if (caps & 0x0001) != 0 {
					capStr = "Filter"
				} else if (caps & 0x0002) != 0 {
					capStr = "Read Only"
				}

				lines[6+row] = fmt.Sprintf(
					"  %c[%02d] %-12.12s "+
						"%-6.6s %-4.4s %-7.7s "+
						"%-10.10s %-13.13s "+
						"[Ready] ",
					marker, i, nameStr, verStr,
					typeStr, sizeStr,
					modeStr, capStr,
				)
			} else {
				lines[6+row] = fmt.Sprintf(
					"  %c[%02d] %-12.12s "+
						"%-6.6s %-4.4s %-7.7s "+
						"%-10.10s %-13.13s "+
						"[Free]  ",
					marker, i,
					"(empty slot)",
					"--", "--", "--", "--", "--",
				)
			}
		}

		lines[6+visRows] = ""
		lines[7+visRows] = " [Up/Dn]=Sel   [L]=Load   " +
			"[U]=Unload   [P]=Path   " +
			"[S]=Save Config   [Q]=Exit"

		renderCenteredTextBlock(lines, 75)
		halConsoleFlush()

		k := halKeyboardWaitKey()
		if k == 0 {
			continue
		}
		if k == keyEsc || k == 'q' || k == 'Q' {
			break
		}
		if k == keyUp {
			selected = (selected - 1 + pluginMaxSlots) %
				pluginMaxSlots
		} else if k == keyDown || k == keyTab {
			selected = (selected + 1) % pluginMaxSlots
		} else if k >= '0' && k <= '9' {
			selected = int(k - '0')
		} else if k == 'p' || k == 'P' {
			sp := modalPromptText(
				"Plugin Search Path",
				"Path (colon-separated):",
				128,
			)
			if sp != "" {
				gPluginSearchPath = sp
			}
		} else if k == 's' || k == 'S' {
			if savePluginCfg() {
				modalAlert(
					"Save Plugin Configuration",
					"[Saved to PLUGIN.CFG]",
					"Press any key to continue",
				)
			} else {
				modalAlert(
					"Save Failed",
					"Could not write to PLUGIN.CFG",
					"Press any key to continue",
				)
			}
		} else if k == 'u' || k == 'U' {
			pluginUnloadSlot(selected)
		} else if k == 'l' || k == 'L' {
			soPath := uiBrowserLoadPluginDialog()
			if soPath != "" {
				resolved := resolveSoPath(soPath)
				target := soPath
				if resolved != "" {
					target = resolved
				}
				if pluginLoadSoIntoSlot(selected, target) < 0 {
					errStr := "Could not load " +
						"shared object."
					cErr := C.c_dlerror()
					if cErr != nil {
						errStr = C.GoString(cErr)
					}
					modalAlert(
						"Load Failed",
						"Could not load shared object.",
						errStr,
					)
				}
			}
		} else if k == 'a' || k == 'A' {
			if gPluginSlots[selected].active {
				pluginExecSlot(selected, 1)
			}
		} else if k == keyEnter {
			if gPluginSlots[selected].active {
				pluginExecSlot(selected, 0)
				break
			} else {
				soPath := uiBrowserLoadPluginDialog()
				if soPath != "" {
					resolved := resolveSoPath(soPath)
					target := soPath
					if resolved != "" {
						target = resolved
					}
					rc := pluginLoadSoIntoSlot(
						selected, target)
					if rc < 0 {
						errStr := "Load error"
						cErr := C.c_dlerror()
						if cErr != nil {
							errStr =
								C.GoString(cErr)
						}
						modalAlert(
							"Load Failed",
							"Load error",
							errStr)
					}
				}
			}
		}
	}

	setIsSplashScreen(prevSplash)
	clearScreen()
	halConsoleSetCursorVis(1)
	if prevSplash == 0 {
		renderAllLines()
	}
}
