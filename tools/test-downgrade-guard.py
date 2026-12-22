#!/usr/bin/env python3
"""Run the AX3000T v2's image check (tree patch 0015) against made-up images (#66).

platform.sh and nand.sh are the image's own, from --rootfs; board_name, rootfs_type and the
logger are stubs, and the chip's spare area is read from a fixture file. Everything runs under
the image's BusyBox (qemu-aarch64): nand.sh needs its shell, the check its grep and tar.
"""
import argparse
import gzip
import io
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

RFS = None
APPLETS = ('awk', 'cat', 'dd', 'grep', 'hexdump', 'tar', 'wc', 'zcat')
BOARD_DIR = 'sysupgrade-xiaomi_mi-router-ax3000t-v2'
OOBSIZE = '/sys/class/mtd/mtd0/oobsize'

FOLLOWS = b'\0nand-ecc-engine\0nand-bus-width\0'
FORCES = b'\0nand-ecc-engine\0nand-ecc-step-size\0nand-ecc-strength\0nand-bus-width\0'
V1 = ('Linux-6.12.94', FORCES)        # v1.0 to v1.14
OLD_V2 = ('Linux-6.18.55', FORCES)    # v2.0.0 to v2.1.3
NEW_V2 = ('Linux-6.18.55', FOLLOWS)   # from v2.1.4


def fit(kind):
    """What the check looks at in a FIT: its description and its device tree's strings, with a
    compressed kernel between them."""
    version, strings = kind
    return (b'\xd0\x0d\xfe\xed\0ARM64 OpenWrt ' + version.encode() + b'\0'
            + gzip.compress(os.urandom(200000)) + b'\xd0\x0d\xfe\xed' + strings)


def image(kind, compress=False, name=BOARD_DIR):
    """A sysupgrade tar around that FIT."""
    kernel = fit(kind)
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode='w', format=tarfile.GNU_FORMAT) as tar:
        folder = tarfile.TarInfo(name + '/')
        folder.type = tarfile.DIRTYPE
        tar.addfile(folder)
        for member, data in (('CONTROL', b'BOARD=xiaomi_mi-router-ax3000t-v2\n'),
                             ('kernel', kernel), ('root', b'hsqs' + os.urandom(50000))):
            info = tarfile.TarInfo(f'{name}/{member}')
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(out.getvalue()) if compress else out.getvalue()


class Guard(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='v2-guard-fixture-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        script = (RFS / 'lib/upgrade/platform.sh').read_text()
        # the two absolute paths the check depends on, each used once
        for path, stand_in in ((OOBSIZE, self.root / 'oobsize'),
                               ('/lib/functions/bootconfig.sh', '/dev/null')):
            self.assertEqual(script.count(path), 1, path)
            script = script.replace(path, str(stand_in))
        nand = (RFS / 'lib/upgrade/nand.sh').read_text().replace('. /lib/functions.sh\n', '')
        common = (RFS / 'lib/upgrade/common.sh').read_text()
        (self.root / 'run.sh').write_text(
            f'{common}\n{nand}\n{script}\n'
            'board_name() { echo xiaomi,mi-router-ax3000t-v2; }\n'
            'rootfs_type() { echo "$ROOTFS_TYPE"; }\n'
            'v() { echo "$*"; }\n'
            'platform_check_image "$1"\n')
        for name in APPLETS:
            wrapper = self.bin / name
            wrapper.write_text(f'#!/bin/sh\nexec qemu-aarch64 -L {RFS} {RFS}/bin/busybox {name} "$@"\n')
            wrapper.chmod(0o755)

    def check(self, data, oobsize, rootfs='overlay'):
        path = self.root / 'image.bin'
        path.write_bytes(data)
        if oobsize is not None:
            (self.root / 'oobsize').write_text(f'{oobsize}\n')
        done = subprocess.run(['qemu-aarch64', '-L', str(RFS), f'{RFS}/bin/busybox', 'ash', str(self.root / 'run.sh'), str(path)], text=True, timeout=60,
                              capture_output=True,
                              env={**os.environ, 'ROOTFS_TYPE': rootfs,
                                   'PATH': f'{self.bin}:/usr/bin:/bin'})
        return done.returncode, done.stdout + done.stderr

    def test_64_byte_chip_in_place(self):
        self.assertEqual(self.check(image(NEW_V2), 64)[0], 0)
        self.assertEqual(self.check(image(OLD_V2), 64)[0], 0)

    def test_v1x_in_place_is_refused_but_can_be_forced(self):
        status, output = self.check(image(V1), 64)
        self.assertEqual(status, 1)
        self.assertIn('RAM installer', output)

    def test_v1x_from_the_ram_installer(self):
        self.assertEqual(self.check(image(V1), 64, 'tmpfs')[0], 0)

    def test_128_byte_chip_takes_what_follows_the_chip(self):
        for rootfs in ('overlay', 'tmpfs'):
            self.assertEqual(self.check(image(NEW_V2), 128, rootfs)[0], 0, rootfs)

    def test_128_byte_chip_never_takes_forced_4_bit(self):
        for kind in (V1, OLD_V2):
            for rootfs in ('overlay', 'tmpfs'):
                status, output = self.check(image(kind), 128, rootfs)
                self.assertEqual(status, 74, (kind[0], rootfs))
                self.assertIn('v2.1.4', output)

    def test_compressed_image(self):
        self.assertEqual(self.check(image(NEW_V2, compress=True), 128)[0], 0)
        self.assertEqual(self.check(image(OLD_V2, compress=True), 128)[0], 74)
        self.assertEqual(self.check(image(V1, compress=True), 64)[0], 1)

    def test_other_containers_that_force_takes(self):
        # sysupgrade -F flashes these without the image metadata: a RAM installer's bare FIT, its
        # UBI, a tar whose folder has the board name's comma, and another build's own folder
        comma = 'sysupgrade-xiaomi,mi-router-ax3000t-v2'
        other = 'sysupgrade-xiaomi_ax3000tv2'
        for name, wrap in (('fit', fit), ('ubi', lambda kind: b'UBI#' + bytes(2044) + fit(kind)),
                           ('comma', lambda kind: image(kind, name=comma)),
                           ('other', lambda kind: image(kind, name=other))):
            for kind in (V1, OLD_V2):
                for rootfs in ('overlay', 'tmpfs'):
                    self.assertEqual(self.check(wrap(kind), 128, rootfs)[0], 74, (name, kind[0], rootfs))
            self.assertEqual(self.check(wrap(V1), 64)[0], 1, name)
            # what the check lets through is left to nand_do_platform_check, which does not know
            # the other build's folder: an ordinary refusal
            passed = 1 if name == 'other' else 0
            self.assertEqual(self.check(wrap(NEW_V2), 128)[0], passed, name)
            self.assertEqual(self.check(wrap(V1), 64, 'tmpfs')[0], passed, name)

    def test_unknown_spare_area(self):
        for oobsize in (None, ''):
            self.assertEqual(self.check(image(OLD_V2), oobsize)[0], 0)
            self.assertEqual(self.check(image(V1), oobsize)[0], 1)

    def test_not_a_sysupgrade_image(self):
        self.assertEqual(self.check(os.urandom(4096), 64)[0], 1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', required=True, type=Path, help='the image\'s root filesystem')
    arguments, rest = parser.parse_known_args()
    RFS = arguments.rootfs.resolve()
    unittest.main(argv=[__file__, *rest])
