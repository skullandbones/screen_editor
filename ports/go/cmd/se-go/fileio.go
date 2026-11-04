// fileio.go - File loading, insertion, saving, and block export.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md Section 7.5-7.8 and Section 13.2.

package main

import (
	"os"
	"path/filepath"
	"strings"
)

func resolveSavePath(path string) string {
	if path == "" {
		return ""
	}
	if len(path) >= 2 && path[1] == ':' {
		if _, err := os.Stat(path); err != nil {
			return path[2:]
		}
	}
	if len(path) >= 3 && path[2] == ':' {
		if _, err := os.Stat(path); err != nil {
			return path[3:]
		}
	}
	return path
}

func caseInsensitiveResolve(filename string) string {
	if filename == "" {
		return ""
	}
	clean := resolveSavePath(filename)
	if _, err := os.Stat(clean); err == nil {
		return clean
	}

	dir := filepath.Dir(clean)
	base := filepath.Base(clean)
	entries, err := os.ReadDir(dir)
	if err != nil {
		return clean
	}

	for _, e := range entries {
		if strings.EqualFold(e.Name(), base) {
			if dir == "." {
				return e.Name()
			}
			return filepath.Join(dir, e.Name())
		}
	}
	return clean
}

func fileLoad(filename string) int {
	if filename == "" {
		return -1
	}
	realPath := caseInsensitiveResolve(filename)
	data, err := os.ReadFile(realPath)
	if err != nil {
		bufferResetEmpty()
		gBuf.mu.Lock()
		gBuf.currentFilename = filename
		gBuf.fileFormat = fmtLinux
		gBuf.mu.Unlock()
		return 0
	}

	baseName := filepath.Base(realPath)
	dispName := filename
	if len(filename) >= 2 && filename[1] == ':' {
		dispName = filename[:2] + baseName
	} else if len(filename) >= 3 && filename[2] == ':' {
		dispName = filename[:3] + baseName
	} else {
		dir := filepath.Dir(filename)
		if dir != "." && dir != "" {
			dispName = filepath.Join(dir, baseName)
		} else {
			dispName = baseName
		}
	}

	bufferResetEmpty()
	gBuf.mu.Lock()
	gBuf.currentFilename = dispName
	gBuf.isLoadingFile = 1
	gBuf.mu.Unlock()

	var parsedLines [][]byte
	var cur []byte
	sawCRLF := false
	sawLF := false

	for i := 0; i < len(data); i++ {
		ch := data[i]
		if ch == 0x1A {
			break
		}
		if ch == '\r' {
			if i+1 < len(data) && data[i+1] == '\n' {
				sawCRLF = true
				i++
			}
			parsedLines = append(parsedLines, cur)
			cur = make([]byte, 0)
		} else if ch == '\n' {
			sawLF = true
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

	fileFmt := uint8(fmtLinux)
	if sawCRLF && !sawLF {
		fileFmt = fmtCPM
	}

	gBuf.mu.Lock()
	gBuf.lines = parsedLines
	gBuf.fileFormat = fileFmt
	gBuf.fileModified = 0
	gBuf.isLoadingFile = 0
	gBuf.curRow = 0
	gBuf.curCol = 0
	gBuf.targetVisCol = 0
	gBuf.viewTopRow = 0
	gBuf.viewLeftCol = 0
	gBuf.mu.Unlock()

	unpackLine(0)
	return 0
}

func fileSave(filename string, format uint8) int {
	if filename == "" {
		return -1
	}

	cr, _ := getCurPos()
	packLine(cr)

	gBuf.mu.Lock()
	tot := len(gBuf.lines)
	lines := make([][]byte, tot)
	for i, l := range gBuf.lines {
		cp := make([]byte, len(l))
		copy(cp, l)
		lines[i] = cp
	}
	gBuf.mu.Unlock()

	var data []byte
	for _, l := range lines {
		data = append(data, l...)
		if format == fmtCPM {
			data = append(data, '\r', '\n')
		} else {
			data = append(data, '\n')
		}
	}

	savePath := resolveSavePath(filename)
	if err := os.WriteFile(savePath, data, 0644); err != nil {
		modalAlert("Save Error", "Failed to write file to disk.", "")
		return -1
	}

	gBuf.mu.Lock()
	gBuf.currentFilename = filename
	gBuf.fileModified = 0
	gBuf.fileFormat = format
	gBuf.mu.Unlock()

	return 0
}

func fileInsert(filename string) int {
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

	cr, _ := getCurPos()
	packLine(cr)

	insertIdx := cr
	for _, l := range parsedLines {
		if insertLineAt(insertIdx, l) == 0 {
			insertIdx++
		}
	}

	gBuf.mu.Lock()
	gBuf.fileModified = 1
	gBuf.mu.Unlock()
	unpackLine(cr)
	return 0
}
