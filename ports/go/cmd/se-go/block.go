// block.go - Text block selection, direct manipulation, and Block Operations.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md Section 9 and golden SE.COM.

package main

import (
	"os"
	"path/filepath"
	"sync"
)

const (
	blockModeOff        = 0
	blockModeSelecting  = 1
	blockModeSolidified = 2
)

type blockState struct {
	blockMode    uint8
	startRow     int
	startCol     int
	endRow       int
	endCol       int
	normStartRow int
	normStartCol int
	normEndRow   int
	normEndCol   int
	clipboard    [][]byte
	mu           sync.Mutex
}

var gBlock blockState

func getBlockMode() uint8 {
	gBlock.mu.Lock()
	defer gBlock.mu.Unlock()
	return gBlock.blockMode
}

func setBlockBounds(mode uint8, sr, sc, er, ec int) {
	gBlock.mu.Lock()
	gBlock.blockMode = mode
	gBlock.startRow = sr
	gBlock.startCol = sc
	gBlock.endRow = er
	gBlock.endCol = ec
	gBlock.mu.Unlock()
	normalizeBlockBounds()
}

func toggleBlockMode() {
	mode := getBlockMode()
	if mode == blockModeOff {
		cr, cc := getCurPos()
		gBlock.mu.Lock()
		gBlock.blockMode = blockModeSelecting
		gBlock.startRow = cr
		gBlock.startCol = cc
		gBlock.endRow = cr
		gBlock.endCol = cc
		gBlock.mu.Unlock()
		normalizeBlockBounds()
	} else {
		cancelBlock()
	}
}

func cancelBlock() {
	gBlock.mu.Lock()
	gBlock.blockMode = blockModeOff
	gBlock.mu.Unlock()
	renderAllLines()
}

func solidifyBlock() {
	if getBlockMode() == blockModeSelecting {
		cr, cc := getCurPos()
		gBlock.mu.Lock()
		gBlock.endRow = cr
		gBlock.endCol = cc
		gBlock.blockMode = blockModeSolidified
		gBlock.mu.Unlock()
		normalizeBlockBounds()
	}
}

func updateSelectingBlockCursor() {
	if getBlockMode() == blockModeSelecting {
		cr, cc := getCurPos()
		gBlock.mu.Lock()
		gBlock.endRow = cr
		gBlock.endCol = cc
		gBlock.mu.Unlock()
		normalizeBlockBounds()
	}
}

func normalizeBlockBounds() {
	gBlock.mu.Lock()
	defer gBlock.mu.Unlock()

	if gBlock.blockMode == blockModeOff {
		gBlock.normStartRow = 0
		gBlock.normStartCol = 0
		gBlock.normEndRow = 0
		gBlock.normEndCol = 0
		return
	}

	sr, sc := gBlock.startRow, gBlock.startCol
	er, ec := gBlock.endRow, gBlock.endCol

	if sr < er || (sr == er && sc <= ec) {
		gBlock.normStartRow = sr
		gBlock.normStartCol = sc
		gBlock.normEndRow = er
		gBlock.normEndCol = ec
	} else {
		gBlock.normStartRow = er
		gBlock.normStartCol = ec
		gBlock.normEndRow = sr
		gBlock.normEndCol = sc
	}
}

func getNormBounds() (int, int, int, int) {
	gBlock.mu.Lock()
	defer gBlock.mu.Unlock()
	return gBlock.normStartRow, gBlock.normStartCol,
		gBlock.normEndRow, gBlock.normEndCol
}

func isLineInBlock(row int) int {
	if getBlockMode() == blockModeOff {
		return 0
	}
	sr, _, er, _ := getNormBounds()
	if row >= sr && row <= er {
		return 1
	}
	return 0
}

func isCharInBlock(row, col int) int {
	if getBlockMode() == blockModeOff {
		return 0
	}
	sr, sc, er, ec := getNormBounds()
	if row < sr || row > er {
		return 0
	}
	if row == sr && row == er {
		if col >= sc && col < ec {
			return 1
		}
		return 0
	}
	if row == sr {
		if col >= sc {
			return 1
		}
		return 0
	}
	if row == er {
		if col < ec {
			return 1
		}
		return 0
	}
	return 1
}

func copyBlock() {
	if getBlockMode() == blockModeOff {
		return
	}
	cr, _ := getCurPos()
	packLine(cr)

	sr, sc, er, ec := getNormBounds()
	var clip [][]byte

	if sr == er {
		line := getLineBytes(sr)
		if sc < len(line) {
			end := ec
			if end > len(line) {
				end = len(line)
			}
			if end > sc {
				part := make([]byte, end-sc)
				copy(part, line[sc:end])
				clip = append(clip, part)
			}
		}
	} else {
		first := getLineBytes(sr)
		if sc < len(first) {
			part := make([]byte, len(first)-sc)
			copy(part, first[sc:])
			clip = append(clip, part)
		} else {
			clip = append(clip, make([]byte, 0))
		}
		for r := sr + 1; r < er; r++ {
			mid := getLineBytes(r)
			part := make([]byte, len(mid))
			copy(part, mid)
			clip = append(clip, part)
		}
		last := getLineBytes(er)
		end := ec
		if end > len(last) {
			end = len(last)
		}
		part := make([]byte, end)
		copy(part, last[:end])
		clip = append(clip, part)
	}

	gBlock.mu.Lock()
	gBlock.clipboard = clip
	gBlock.mu.Unlock()
}

func deleteBlock() {
	if getBlockMode() == blockModeOff {
		return
	}
	cr, _ := getCurPos()
	packLine(cr)

	sr, sc, er, ec := getNormBounds()

	if sr == er {
		line := getLineBytes(sr)
		var newLine []byte
		if sc < len(line) {
			newLine = append(newLine, line[:sc]...)
			if ec < len(line) {
				newLine = append(newLine, line[ec:]...)
			}
		} else {
			newLine = line
		}
		gBuf.mu.Lock()
		gBuf.lines[sr] = newLine
		gBuf.curRow = sr
		gBuf.curCol = sc
		gBuf.fileModified = 1
		gBuf.mu.Unlock()
	} else {
		first := getLineBytes(sr)
		last := getLineBytes(er)

		var merged []byte
		if sc < len(first) {
			merged = append(merged, first[:sc]...)
		} else {
			merged = append(merged, first...)
		}
		if ec < len(last) {
			merged = append(merged, last[ec:]...)
		}

		gBuf.mu.Lock()
		gBuf.lines[sr] = merged
		delCount := er - sr
		gBuf.lines = append(gBuf.lines[:sr+1], gBuf.lines[er+1:]...)
		if len(gBuf.lines) == 0 {
			gBuf.lines = [][]byte{make([]byte, 0)}
		}
		gBuf.curRow = sr
		gBuf.curCol = sc
		gBuf.fileModified = 1
		gBuf.mu.Unlock()
		_ = delCount
	}

	cancelBlock()
	unpackLine(sr)
	vis := calcVisualCol()
	gBuf.mu.Lock()
	gBuf.targetVisCol = vis
	gBuf.mu.Unlock()
	updateHorizontalPan()
	renderAllLines()
}

func cutBlock() {
	copyBlock()
	deleteBlock()
}

func pasteBlock() {
	gBlock.mu.Lock()
	clipLen := len(gBlock.clipboard)
	if clipLen == 0 {
		gBlock.mu.Unlock()
		return
	}
	clip := make([][]byte, clipLen)
	for i, c := range gBlock.clipboard {
		cp := make([]byte, len(c))
		copy(cp, c)
		clip[i] = cp
	}
	gBlock.mu.Unlock()

	cr, cc := getCurPos()
	packLine(cr)
	line := getLineBytes(cr)

	if clipLen == 1 {
		col := cc
		if col > len(line) {
			col = len(line)
		}
		var newLine []byte
		newLine = append(newLine, line[:col]...)
		newLine = append(newLine, clip[0]...)
		newLine = append(newLine, line[col:]...)

		gBuf.mu.Lock()
		gBuf.lines[cr] = newLine
		gBuf.curCol = col + len(clip[0])
		gBuf.fileModified = 1
		gBuf.mu.Unlock()
		unpackLine(cr)
	} else {
		col := cc
		if col > len(line) {
			col = len(line)
		}
		prefix := line[:col]
		suffix := line[col:]

		var firstLine []byte
		firstLine = append(firstLine, prefix...)
		firstLine = append(firstLine, clip[0]...)

		var lastLine []byte
		lastLine = append(lastLine, clip[clipLen-1]...)
		lastLine = append(lastLine, suffix...)

		gBuf.mu.Lock()
		gBuf.lines[cr] = firstLine
		for i := 1; i < clipLen-1; i++ {
			tailPart := gBuf.lines[cr+i:]
			gBuf.lines = append(
				gBuf.lines[:cr+i],
				append([][]byte{clip[i]}, tailPart...)...,
			)
		}
		insertIdx := cr + clipLen - 1
		tailPart := gBuf.lines[insertIdx:]
		gBuf.lines = append(
			gBuf.lines[:insertIdx],
			append([][]byte{lastLine}, tailPart...)...,
		)
		gBuf.curRow = insertIdx
		gBuf.curCol = len(clip[clipLen-1])
		gBuf.fileModified = 1
		gBuf.mu.Unlock()
		unpackLine(insertIdx)
	}

	vis := calcVisualCol()
	gBuf.mu.Lock()
	gBuf.targetVisCol = vis
	gBuf.mu.Unlock()
	updateHorizontalPan()
	renderAllLines()
}

func blockOperationsMenu() {
	if getBlockMode() == blockModeOff {
		modalAlert("Block Error", "No active block selected.", "")
		return
	}

	activeRows, activeCols := getActiveDims()
	width := uint8(50)
	height := uint8(10)
	top := uint8(1)
	if activeRows > height {
		top = ((activeRows - height) / 2) + 1
	}
	left := uint8(1)
	if activeCols > width {
		left = ((activeCols - width) / 2) + 1
	}

	halConsoleSetCursorVis(0)
	modalDrawFrame(top, left, width, height, "Block Operations")
	modalDrawRowCentered(top+3, left, width, "[C] Copy block to cursor")
	modalDrawRowCentered(top+4, left, width, "[M] Move block to cursor")
	modalDrawRowCentered(top+5, left, width, "[D] Delete block")
	modalDrawRowCentered(top+6, left, width, "[W] Write block to file")
	modalDrawRowCentered(top+7, left, width, "[ESC] Cancel")
	halConsoleFlush()

	for {
		k := halKeyboardWaitKey()
		switch k {
		case 'c', 'C':
			copyBlock()
			pasteBlock()
			return
		case 'm', 'M':
			cutBlock()
			pasteBlock()
			return
		case 'd', 'D', keyDel, keyCtrlY:
			deleteBlock()
			return
		case 'w', 'W':
			renderAllLines()
			if fname := uiBrowserSaveBlockDialog(); fname != "" {
				blockSaveToFile(fname)
			}
			return
		case keyEsc, keyCtrlU:
			renderAllLines()
			return
		}
	}
}

func blockSaveToFile(filename string) int {
	if getBlockMode() == blockModeOff || filename == "" {
		return -1
	}
	sr, sc, er, ec := getNormBounds()
	cr, _ := getCurPos()
	packLine(cr)

	var lines [][]byte
	if sr == er {
		line := getLineBytes(sr)
		end := ec
		if end > len(line) {
			end = len(line)
		}
		if sc < end {
			lines = append(lines, line[sc:end])
		} else {
			lines = append(lines, make([]byte, 0))
		}
	} else {
		first := getLineBytes(sr)
		if sc < len(first) {
			lines = append(lines, first[sc:])
		} else {
			lines = append(lines, make([]byte, 0))
		}
		for r := sr + 1; r < er; r++ {
			lines = append(lines, getLineBytes(r))
		}
		last := getLineBytes(er)
		end := ec
		if end > len(last) {
			end = len(last)
		}
		lines = append(lines, last[:end])
	}

	var data []byte
	isCPM := gBuf.fileFormat == fmtCPM
	for _, l := range lines {
		data = append(data, l...)
		if isCPM {
			data = append(data, '\r', '\n')
		} else {
			data = append(data, '\n')
		}
	}

	savePath := resolveSavePath(filename)
	if err := os.WriteFile(savePath, data, 0644); err != nil {
		modalAlert("Save Error", "Failed to write block file.", "")
		return -1
	}
	base := filepath.Base(savePath)
	modalNotifyStatus("Save Complete", "Block saved as "+base)
	return 0
}

func blockInsertFromFile(filename string) int {
	if filename == "" {
		return -1
	}
	realPath := caseInsensitiveResolve(filename)
	data, err := os.ReadFile(realPath)
	if err != nil {
		modalFileNotFound(filename)
		return -1
	}

	var parsedLines [][]byte
	var cur []byte
	for i := 0; i < len(data); i++ {
		ch := data[i]
		if ch == 0x1A {
			break
		}
		if ch == '\r' {
			if i+1 < len(data) && data[i+1] == '\n' {
				i++
			}
			parsedLines = append(parsedLines, cur)
			cur = make([]byte, 0)
		} else if ch == '\n' {
			parsedLines = append(parsedLines, cur)
			cur = make([]byte, 0)
		} else {
			if len(cur) < maxInputLineChars {
				cur = append(cur, ch)
			}
		}
	}
	if len(cur) > 0 || len(parsedLines) == 0 {
		parsedLines = append(parsedLines, cur)
	}

	gBlock.mu.Lock()
	gBlock.clipboard = parsedLines
	gBlock.mu.Unlock()
	pasteBlock()
	return 0
}
