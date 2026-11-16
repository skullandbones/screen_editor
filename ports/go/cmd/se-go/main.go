// main.go - Linux Native Go Profile entry point for SE (se-go).
// Part of SE.COM / Linux Native Go Profile (se-go).
// Adheres strictly to UI_UX_DESIGN.md and golden SE.COM.

package main

import (
	"fmt"
	"os"
	"strconv"
	"strings"
)

func printUsage(prog string) {
	fmt.Printf(
		"SE.COM (%s) - Screen Editor (Linux Native Profile)\n",
		seVersionStr,
	)
	fmt.Printf("Usage: %s [options] [filename]\n", prog)
	fmt.Println("Options:")
	fmt.Println(
		"  --config <file>   Load configuration from specified file",
	)
	fmt.Println("  --help, -h        Display this help message")
}

func main() {
	args := os.Args
	prog := "se-go"
	if len(args) > 0 {
		prog = args[0]
	}

	cfgPath := ""
	filePath := ""
	targetLine := 0

	i := 1
	for i < len(args) {
		arg := args[i]
		if arg == "--help" || arg == "-h" {
			printUsage(prog)
			return
		} else if arg == "--config" && i+1 < len(args) {
			cfgPath = args[i+1]
			i++
		} else if (arg == "-l" || arg == "--line") && i+1 < len(args) {
			if n, err := strconv.Atoi(args[i+1]); err == nil {
				targetLine = n
			}
			i++
		} else if !strings.HasPrefix(arg, "-") {
			if colon := strings.LastIndexByte(arg, ':'); colon > 0 {
				suffix := arg[colon+1:]
				n, err := strconv.Atoi(suffix)
				if err == nil && n > 0 {
					filePath = arg[:colon]
					targetLine = n
					i++
					continue
				}
			}
			filePath = arg
		}
		i++
	}

	configInitDefaults()
	if cfgPath != "" {
		configLoadFile(cfgPath)
	} else {
		configLoad()
	}

	bufferInit()
	halConsoleInit()
	defer halConsoleShutdown()

	editorInit()
	pluginInitRegistry()
	pluginAutoloadMgr()
	defer pluginCleanup()

	if filePath != "" {
		fileLoad(filePath)
		if targetLine > 0 {
			editorJumpToLine(targetLine)
		}
		setIsSplashScreen(0)
		clearScreen()
		renderAllLines()
	}

	editorMainLoop()
}
