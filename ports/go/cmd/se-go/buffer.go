// buffer.go - Document line buffer and active line workspace.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Supports up to 32,768 lines and 1,000 characters per line.

package main

import (
	"sync"
)

const maxDocLinesDefault = 32768

type bufferState struct {
	lines           [][]byte
	maxDocLines     int
	viewTopRow      int
	viewLeftCol     int
	curRow          int
	curCol          int
	targetVisCol    int
	insertMode      uint8
	fileModified    uint8
	activeLineBuf   []byte
	activeLineDirty uint8
	currentFilename string
	fileFormat      uint8
	isLoadingFile   uint8
	mu              sync.Mutex
}

var gBuf bufferState

func bufferInit() int {
	bufferResetEmpty()
	return 0
}

func bufferResetEmpty() {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()

	gBuf.lines = [][]byte{make([]byte, 0)}
	gBuf.maxDocLines = maxDocLinesDefault
	gBuf.viewTopRow = 0
	gBuf.viewLeftCol = 0
	gBuf.curRow = 0
	gBuf.curCol = 0
	gBuf.targetVisCol = 0
	gBuf.insertMode = 1
	gBuf.fileModified = 0
	gBuf.activeLineBuf = make([]byte, 0)
	gBuf.activeLineDirty = 0
	gBuf.currentFilename = ""
	gBuf.fileFormat = fmtLinux
	gBuf.isLoadingFile = 0
}

func unpackLine(row int) {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()

	if row < 0 || row >= len(gBuf.lines) {
		gBuf.activeLineBuf = make([]byte, 0)
		gBuf.activeLineDirty = 0
		return
	}

	src := gBuf.lines[row]
	lineLen := len(src)
	if lineLen > maxLineChars {
		lineLen = maxLineChars
	}
	cp := make([]byte, lineLen)
	copy(cp, src[:lineLen])
	gBuf.activeLineBuf = cp
	gBuf.activeLineDirty = 0
}

func packLine(row int) {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()

	if gBuf.activeLineDirty == 0 || row < 0 || row >= len(gBuf.lines) {
		return
	}

	lineLen := len(gBuf.activeLineBuf)
	if lineLen > maxLineChars {
		lineLen = maxLineChars
	}
	cp := make([]byte, lineLen)
	copy(cp, gBuf.activeLineBuf[:lineLen])
	gBuf.lines[row] = cp
	gBuf.activeLineDirty = 0
}

func insertLineAt(row int, text []byte) int {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()

	if len(gBuf.lines) >= gBuf.maxDocLines {
		return -1
	}

	lineLen := len(text)
	if lineLen > maxLineChars {
		lineLen = maxLineChars
	}
	cp := make([]byte, lineLen)
	copy(cp, text[:lineLen])

	if row >= len(gBuf.lines) {
		gBuf.lines = append(gBuf.lines, cp)
	} else if row < 0 {
		gBuf.lines = append([][]byte{cp}, gBuf.lines...)
	} else {
		gBuf.lines = append(
			gBuf.lines[:row],
			append([][]byte{cp}, gBuf.lines[row:]...)...,
		)
	}
	gBuf.fileModified = 1
	return 0
}

func deleteLineAt(row int) int {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()

	if row < 0 || row >= len(gBuf.lines) {
		return -1
	}

	if len(gBuf.lines) <= 1 {
		gBuf.lines[0] = make([]byte, 0)
		gBuf.activeLineBuf = make([]byte, 0)
		gBuf.activeLineDirty = 1
		gBuf.fileModified = 1
		return 0
	}

	gBuf.lines = append(gBuf.lines[:row], gBuf.lines[row+1:]...)
	gBuf.fileModified = 1
	return 0
}

func getTotalLines() int {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()
	return len(gBuf.lines)
}

func getLineBytes(row int) []byte {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()

	if row < 0 || row >= len(gBuf.lines) {
		return nil
	}
	if row == gBuf.curRow && gBuf.activeLineDirty != 0 {
		cp := make([]byte, len(gBuf.activeLineBuf))
		copy(cp, gBuf.activeLineBuf)
		return cp
	}
	src := gBuf.lines[row]
	cp := make([]byte, len(src))
	copy(cp, src)
	return cp
}

func getLineLen(row int) int {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()

	if row < 0 || row >= len(gBuf.lines) {
		return 0
	}
	if row == gBuf.curRow && gBuf.activeLineDirty != 0 {
		return len(gBuf.activeLineBuf)
	}
	return len(gBuf.lines[row])
}

func setLineBytes(row int, data []byte) {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()

	if row < 0 || row >= len(gBuf.lines) {
		return
	}
	copyLen := len(data)
	if copyLen > maxLineChars {
		copyLen = maxLineChars
	}
	cp := make([]byte, copyLen)
	copy(cp, data[:copyLen])
	gBuf.lines[row] = cp
	if row == gBuf.curRow {
		gBuf.activeLineBuf = make([]byte, copyLen)
		copy(gBuf.activeLineBuf, cp)
		gBuf.activeLineDirty = 0
	}
	gBuf.fileModified = 1
}

func getCurPos() (int, int) {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()
	return gBuf.curRow, gBuf.curCol
}

func setCurPos(row, col int) {
	gBuf.mu.Lock()
	defer gBuf.mu.Unlock()
	gBuf.curRow = row
	gBuf.curCol = col
}
