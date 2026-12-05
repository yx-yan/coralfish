# ResearchOS.app: a native window around the local ResearchOS server (see Sources/main.swift).
APP_NAME := ResearchOS
ROOT     := $(abspath ../..)
BUILD    := build/$(APP_NAME).app
DEST     := $(HOME)/Applications/$(APP_NAME).app

.PHONY: build frontend run install uninstall clean

# The interface the server serves; rebuild after pulling frontend changes.
frontend:
	cd "$(ROOT)/frontend" && npm run build

build/AppIcon.icns: $(ROOT)/frontend/public/favicon.svg
	mkdir -p build/AppIcon.iconset build/svg
	qlmanage -t -s 1024 -o build/svg "$<" >/dev/null
	for s in 16 32 128 256 512; do \
	  sips -z $$s $$s build/svg/favicon.svg.png --out build/AppIcon.iconset/icon_$${s}x$${s}.png >/dev/null; \
	  sips -z $$((s*2)) $$((s*2)) build/svg/favicon.svg.png --out build/AppIcon.iconset/icon_$${s}x$${s}@2x.png >/dev/null; \
	done
	iconutil -c icns build/AppIcon.iconset -o $@

build: frontend build/AppIcon.icns
	mkdir -p "$(BUILD)/Contents/MacOS" "$(BUILD)/Contents/Resources"
	sed 's|__ROOT__|$(ROOT)|' Resources/Info.plist > "$(BUILD)/Contents/Info.plist"
	cp build/AppIcon.icns "$(BUILD)/Contents/Resources/AppIcon.icns"
	swiftc -O -target arm64-apple-macos14 Sources/main.swift -o "$(BUILD)/Contents/MacOS/$(APP_NAME)"
	codesign --force --sign - "$(BUILD)"

run: build
	open "$(BUILD)"

# Copy the app to ~/Applications (open it from Launchpad, Spotlight or the Dock). ditto replaces the
# bundle's files in place, so no folder is deleted.
install: build
	mkdir -p "$(HOME)/Applications"
	ditto "$(BUILD)" "$(DEST)"
	@echo "Installed $(DEST)"

uninstall:
	@echo "Move $(DEST) to the Trash to remove ResearchOS.app (your data stays in $(ROOT)/data)."

clean:
	@echo "Delete desktop/macos/build to clean (it is git-ignored)."
