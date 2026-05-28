APP      := SmartNeedle
MAIN     := main.py
VENV     := .venv
PIP      := $(VENV)/bin/pip
PYI      := $(VENV)/bin/pyinstaller

PYI_FLAGS := \
	--noconfirm \
	--clean \
	--onefile \
	--windowed \
	--collect-data customtkinter \
	--collect-all pymupdf \
	--hidden-import PIL._tkinter_finder \
	--name $(APP)
#	--icon assets/icon.png

.PHONY: all build package clean deps

all: package

deps:
	$(PIP) install --quiet pyinstaller

build: deps
	$(PYI) $(PYI_FLAGS) \
		--distpath dist/linux \
		$(MAIN)

package: build
	tar -czf dist/$(APP)-linux-x86_64.tar.gz -C dist/linux $(APP)
	@echo ">>> dist/$(APP)-linux-x86_64.tar.gz"

clean:
	rm -rf build dist *.spec
