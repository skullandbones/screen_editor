// browser.go - Tier 1 Full-Screen File Open, Insert, Save, and Save Block.
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md Section 7.5-7.10 and golden SE.COM.

package main

import (
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
)

const (
	browserModeOpen      = 0
	browserModeSave      = 1
	browserModeInsert    = 2
	browserModeSaveBlock = 3
)

const maxBrowserFiles = 256

type browserState struct {
	targetLine int
	mu         sync.Mutex
}

var gBrowser browserState

func getBrowserTargetLine() int {
	gBrowser.mu.Lock()
	defer gBrowser.mu.Unlock()
	return gBrowser.targetLine
}

func setBrowserTargetLine(line int) {
	gBrowser.mu.Lock()
	defer gBrowser.mu.Unlock()
	gBrowser.targetLine = line
}

func splitFilenameAndLine(input string) (string, int) {
	colon := strings.LastIndexByte(input, ':')
	if colon > 0 && colon+1 < len(input) {
		suffix := input[colon+1:]
		if n, err := strconv.Atoi(suffix); err == nil && n > 0 {
			return input[:colon], n
		}
	}
	return input, 0
}

func matchWildcard(pattern, text []byte) bool {
	pi := 0
	ti := 0
	starP := -1
	starT := 0

	for ti < len(text) {
		matchCh := false
		if pi < len(pattern) {
			if pattern[pi] == '?' {
				matchCh = true
			} else {
				pStr := string(pattern[pi : pi+1])
				tStr := string(text[ti : ti+1])
				matchCh = strings.EqualFold(pStr, tStr)
			}
		}
		if matchCh {
			pi++
			ti++
		} else if pi < len(pattern) && pattern[pi] == '*' {
			starP = pi
			pi++
			starT = ti
		} else if starP != -1 {
			pi = starP + 1
			starT++
			ti = starT
		} else {
			return false
		}
	}
	for pi < len(pattern) && pattern[pi] == '*' {
		pi++
	}
	return pi == len(pattern)
}

func isFilterSpec(input string) bool {
	if input == "" {
		return false
	}
	if strings.ContainsAny(input, "*?") {
		return true
	}
	if len(input) == 2 && input[1] == ':' {
		return true
	}
	if len(input) >= 2 && len(input) <= 3 && input[len(input)-1] == ':' {
		for i := 0; i < len(input)-1; i++ {
			if input[i] < '0' || input[i] > '9' {
				return false
			}
		}
		return true
	}
	return false
}

func scanDirectory(filter string) ([]string, string) {
	scanDir := "."
	pattern := "*.*"

	if filter != "" {
		if strings.Contains(filter, "/") {
			scanDir = filepath.Dir(filter)
			pattern = filepath.Base(filter)
		} else {
			pattern = filter
		}
	}

	entries, err := os.ReadDir(scanDir)
	if err != nil {
		return nil, pattern
	}

	var files []string
	patBytes := []byte(pattern)
	for _, e := range entries {
		if e.IsDir() {
			continue
		}
		name := e.Name()
		if len(patBytes) > 0 && pattern != "*.*" && pattern != "*" {
			if !matchWildcard(patBytes, []byte(name)) {
				continue
			}
		}
		files = append(files, name)
		if len(files) >= maxBrowserFiles {
			break
		}
	}

	sort.Strings(files)
	return files, pattern
}

func runBrowserDialog(mode uint8, defaultName string) string {
	activeRows, activeCols := getActiveDims()
	availRows := int(activeRows) - 1
	if availRows < 1 {
		availRows = 23
	}

	title := "File Open"
	promptLabel := "File to Open: "
	switch mode {
	case browserModeSave:
		title = "Save File"
		promptLabel = "Save As: "
	case browserModeInsert:
		title = "Insert File"
		promptLabel = "File to Insert: "
	case browserModeSaveBlock:
		title = "Save Block"
		promptLabel = "Save Block As: "
	}

	filter := "*.*"
	inputBuf := []byte(defaultName)
	inputPos := len(inputBuf)

	for {
		files, actPat := scanDirectory(filter)
		_ = actPat

		clearScreen()
		halConsoleLocate(1, 1)
		halConsolePutc('~')
		centerTitle := fmt.Sprintf("=== %s ===", title)
		titleCol := 2
		if int(activeCols) > len(centerTitle) {
			titleCol = ((int(activeCols) - len(centerTitle)) / 2) +
				1
		}
		halConsoleLocate(1, uint8(titleCol))
		halConsolePuts(centerTitle)
		halConsoleClearEol()

		fileRows := availRows - 4
		if fileRows < 1 {
			fileRows = 1
		}
		numCols := 4
		colWidth := int(activeCols) / numCols
		if colWidth < 18 {
			colWidth = 18
		}

		for r := 0; r < fileRows; r++ {
			screenRow := uint8(2 + r)
			halConsoleLocate(screenRow, 1)
			halConsolePutc('~')
			for c := 0; c < numCols; c++ {
				idx := c*fileRows + r
				if idx < len(files) {
					disp := files[idx]
					if len(disp) > colWidth-2 {
						disp = disp[:colWidth-2]
					}
					x := 3 + c*colWidth
					if x < int(activeCols) {
						halConsoleLocate(
							screenRow,
							uint8(x),
						)
						halConsolePuts(disp)
					}
				}
			}
			halConsoleClearEol()
		}

		divRow := uint8(availRows - 2)
		halConsoleLocate(divRow, 1)
		halConsolePutc('~')
		for i := 2; i < int(activeCols); i++ {
			halConsolePutc('-')
		}
		halConsoleClearEol()

		promptRow := uint8(availRows - 1)
		halConsoleLocate(promptRow, 1)
		halConsolePutc('~')
		halConsoleLocate(promptRow, 3)
		halConsolePuts(promptLabel)
		dispInput := string(inputBuf)
		halConsolePuts(dispInput)
		halConsoleClearEol()

		helpRow := uint8(availRows)
		halConsoleLocate(helpRow, 1)
		halConsolePutc('~')
		helpStr := "[Enter] Select/Filter  [ESC] Cancel"
		halConsoleLocate(helpRow, 3)
		halConsolePuts(helpStr)
		halConsoleClearEol()

		renderStatusBar()

		cursorX := 3 + len(promptLabel) + inputPos
		if cursorX > int(activeCols) {
			cursorX = int(activeCols)
		}
		halConsoleLocate(promptRow, uint8(cursorX))
		halConsoleSetCursorVis(1)
		halConsoleFlush()

		k := halKeyboardWaitKey()
		switch k {
		case keyEnter:
			halConsoleSetCursorVis(0)
			trimmed := strings.TrimSpace(string(inputBuf))
			if trimmed == "" {
				return ""
			}
			if isFilterSpec(trimmed) {
				filter = trimmed
				inputBuf = nil
				inputPos = 0
				continue
			}
			fname, line := splitFilenameAndLine(trimmed)
			if line > 0 {
				setBrowserTargetLine(line)
			}
			isSaveMode := mode == browserModeSave ||
				mode == browserModeSaveBlock
			if isSaveMode {
				if _, err := os.Stat(fname); err == nil {
					res := modalConfirmOverwrite(fname)
					if res != modalResYes {
						continue
					}
				}
			}
			return fname
		case keyEsc, keyCtrlU:
			halConsoleSetCursorVis(0)
			return ""
		case keyBs:
			if inputPos > 0 {
				inputBuf = append(
					inputBuf[:inputPos-1],
					inputBuf[inputPos:]...,
				)
				inputPos--
			}
		case keyDel:
			if inputPos < len(inputBuf) {
				inputBuf = append(
					inputBuf[:inputPos],
					inputBuf[inputPos+1:]...,
				)
			}
		case keyLeft:
			if inputPos > 0 {
				inputPos--
			}
		case keyRight:
			if inputPos < len(inputBuf) {
				inputPos++
			}
		case keyHome, keyCtrlA:
			inputPos = 0
		case keyEnd, keyCtrlE:
			inputPos = len(inputBuf)
		default:
			if k >= 32 && k <= 126 &&
				len(inputBuf) < maxFilenameLen {
				inputBuf = append(
					inputBuf[:inputPos],
					append([]byte{k},
						inputBuf[inputPos:]...)...,
				)
				inputPos++
			}
		}
	}
}

func uiBrowserOpenDialog() string {
	return runBrowserDialog(browserModeOpen, "")
}

func uiBrowserSaveDialog() string {
	gBuf.mu.Lock()
	defName := gBuf.currentFilename
	gBuf.mu.Unlock()
	return runBrowserDialog(browserModeSave, defName)
}

func uiBrowserSaveBlockDialog() string {
	return runBrowserDialog(browserModeSaveBlock, "")
}
