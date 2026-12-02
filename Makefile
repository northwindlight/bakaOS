.DEFAULT_GOAL := all
.NOTPARALLEL:
.PHONY: all help doctor prepare userspace openssh initramfs kernel firmware pack-boot image qemu check test
help:
	@python3 scripts/baka.py --help
all doctor prepare userspace openssh initramfs kernel firmware pack-boot image qemu check:
	python3 scripts/baka.py $@
test:
	python3 -m unittest discover -s tests -v
