#!/usr/bin/env python3
"""Five offline groups for RC1-I. Mounts, properties, reboot and TEE are fakes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess as sp
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SHELL = json.loads(os.environ.get('A9_RECOVERY_TEST_SHELL', '["sh"]'))
PARSER = argparse.ArgumentParser()
PARSER.add_argument('--core', type=Path, required=True)
PARSER.add_argument('--cxx', required=True)
PARSER.add_argument('--make', required=True)
ARGS, REMAINING = PARSER.parse_known_args()


def run(args, **kw):
    return sp.run(list(map(str, args)), text=True, capture_output=True, timeout=40, **kw)


def core_copy(dest):
    dest.mkdir(parents=True)
    for name in json.loads((ROOT / 'recovery/core-patch.json').read_text())['files']:
        shutil.copyfile(ARGS.core / name, dest / name)


def prepare(core, check=False, tree=ROOT):
    return run(['python3', tree / 'recovery/tools/prepare-core.py', '--recovery', core, *(['--check'] if check else [])])


def body(text, signature):
    start = text.index(signature); opening = text.index('{', start); depth = 1; end = opening + 1
    while depth:
        if text[end] == '{': depth += 1
        if text[end] == '}': depth -= 1
        end += 1
    return text[start:end]


class ReleaseTests(unittest.TestCase):
    def test_1_native_reboot_guard_and_patch(self):
        with tempfile.TemporaryDirectory(prefix='a9-core-') as t:
            root = Path(t); core = root / 'core'; core_copy(core)
            self.assertNotEqual(prepare(core, True).returncode, 0)
            result = prepare(core); self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(prepare(core).returncode, 0)
            self.assertEqual(prepare(core, True).returncode, 0)
            functions = (core / 'twrp-functions.cpp').read_text()
            methods = body(functions, 'bool TWFunc::Commit_Data_Checkpoint()') + '\n' + body(functions, 'int TWFunc::tw_reboot(')
            stub = r'''
#include <string>
#include <cassert>
using std::string;
enum RebootCommand {rb_current,rb_system,rb_recovery,rb_bootloader,rb_poweroff,rb_download,rb_edl,rb_fastboot};
static int requested=0, script_status=0;
struct DataManager {static void Flush(){}};
static void gui_err(const char*){}
static void fake_sync(){}
#define sync() fake_sync()
#define ANDROID_RB_PROPERTY "sys.powerctl"
#define GR_EPD_POWEROFF_IMAGE "fixture"
static bool gr_epd_active(){return false;}
static void gr_epd_show_image(const char*,int){}
static int property_set(const char*,const char*){++requested;return 0;}
struct TWFunc {
 static bool Path_Exists(const char*){return true;}
 static int Exec_Cmd(const string&,bool){return script_status;}
 static bool Commit_Data_Checkpoint();
 static int tw_reboot(RebootCommand);
 static void Update_Log_File(){}
 static void Update_Intent_File(const string&){}
 static void check_and_run_script(const char*,const char*){}
};
'''
            main = '''
int main(){
 for(int mode=rb_current;mode<=rb_fastboot;++mode){
  script_status=1;requested=0;assert(TWFunc::tw_reboot(static_cast<RebootCommand>(mode))==-1);assert(requested==0);
  script_status=0;requested=0;assert(TWFunc::tw_reboot(static_cast<RebootCommand>(mode))==0);assert(requested==1);
 }
}
'''
            program = root / 'probe.cpp'; program.write_text(stub + methods + main)
            env = dict(os.environ); env.pop('LD_LIBRARY_PATH', None)
            compiled = run([ARGS.cxx, '-std=c++17', '-Wall', '-Wextra', '-Werror', program, '-o', root / 'probe'], env=env)
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            self.assertEqual(run([root / 'probe'], env=env).returncode, 0)
            manager = (core / 'partitionmanager.cpp').read_text()
            for signature in ('int TWPartitionManager::Run_Backup(', 'int TWPartitionManager::Run_Restore('):
                function = body(manager, signature)
                self.assertLess(function.index('Commit_Data_Checkpoint()'), function.rindex('UnMount_Main_Partitions()'))
            before = {p.name:p.read_bytes() for p in core.iterdir()}
            (core / 'twrp.cpp').write_text('unexpected source\n')
            self.assertNotEqual(prepare(core).returncode, 0)
            for name, data in before.items():
                if name != 'twrp.cpp': self.assertEqual((core / name).read_bytes(), data)

    def test_2_checkpoint_commit_and_failure(self):
        for case in ('absent','enabled','disabled','mount-fail','readback-fail'):
            with self.subTest(case=case), tempfile.TemporaryDirectory(prefix='a9-checkpoint-') as t:
                root = Path(t); (root / 'props').mkdir(); calls = root / 'calls'; calls.touch()
                row = '' if case == 'absent' else '/dev/fake /data f2fs rw,checkpoint=' + ('enable' if case == 'enabled' else 'disable:32') + ' 0 0\n'
                (root / 'mounts').write_text(row)
                functions = r'''
setprop() { echo "$2" > "$FIXTURE/props/$1"; }
sync() { echo sync >> "$FIXTURE/calls"; }
mount() {
 echo mount >> "$FIXTURE/calls"
 [ "$*" = '-o remount,checkpoint=enable /data' ] || return 1
 [ "$CASE" != mount-fail ] || return 1
 [ "$CASE" = readback-fail ] || echo '/dev/fake /data f2fs rw,checkpoint=enable 0 0' > "$FIXTURE/mounts"
}
'''
                source = (ROOT / 'recovery/root/system/bin/a9-checkpoint-commit.sh').read_text().replace('/proc/mounts', str(root / 'mounts'))
                script = root / 'program'; script.write_text(source.replace('set -eu', 'set -eu\n' + functions))
                result = run([*SHELL, script], env=dict(os.environ, FIXTURE=t, CASE=case))
                self.assertEqual(result.returncode == 0, case not in ('mount-fail','readback-fail'), result.stderr)
                events = calls.read_text().splitlines()
                self.assertEqual(events.count('mount'), int(case not in ('absent','enabled')))
                if result.returncode == 0:
                    self.assertEqual((root / 'props/twrp.a9.checkpoint_state').read_text().strip(), 'committed')
                    self.assertIn('sync', events)
                else:
                    self.assertNotIn('sync', events)

    def test_3_exact_selected_rom_properties(self):
        cases = [('stock','_a','11','30','2022-04-05','2022-04-05',True),
                 ('los23','_b','16','36','2026-06-05','2022-04-05',True),
                 ('los24','_a','17','37','2026-10-01','2026-10-01',True),
                 ('invalid','_a','17','37','2026-02-30','2026-10-01',False),
                 ('alias-conflict','_b','17','37','2026-10-01','2026-10-01',False)]
        for name, slot, release, sdk, patch, vpatch, passes in cases:
            with self.subTest(case=name), tempfile.TemporaryDirectory(prefix='a9-rom-') as t:
                root = Path(t); (root / 'props').mkdir(); (root / 'calls').touch()
                (root / 'props/ro.build.version.sdk').write_text('32\n')
                (root / 'dev/block/mapper').mkdir(parents=True)
                for suffix in ('_a','_b'):
                    for base in ('system','vendor'):
                        image = root / 'images' / (base + suffix); image.mkdir(parents=True)
                        (root / 'dev/block/mapper' / (base + suffix)).write_text('block fixture')
                        if base == 'system':
                            (image / 'build.prop').write_text(f'ro.build.version.release={release if suffix==slot else "9"}\nro.build.version.sdk={sdk}\nro.build.version.security_patch={patch}\n')
                        else:
                            (image / 'build.prop').write_text(f'ro.vendor.build.security_patch={vpatch}\n' + ('ro.vendor.build.version.security_patch=2022-01-01\n' if name=='alias-conflict' else ''))
                hashes = {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / 'images').rglob('*') if p.is_file()}
                functions = r'''
getprop() { if [ "$1" = ro.boot.slot_suffix ]; then echo "$SLOT"; else cat "$FIXTURE/props/$1" 2>/dev/null; fi; }
setprop() { echo "$2" > "$FIXTURE/props/$1"; }
resetprop() { [ "$1" = -n ] || return 1; shift; echo "$2" > "$FIXTURE/props/$1"; }
mount() {
 [ "$1 $2 $3 $4" = '-t ext4 -o ro,noload' ] || return 1
 part=${5##*/}; cp -R "$FIXTURE/images/$part/." "$6/"
}
umount() { echo unmount >> "$FIXTURE/calls"; }
'''
                source = (ROOT / 'recovery/root/system/bin/a9-crypto-rom-props.sh').read_text()
                source = source.replace('/tmp/a9-crypto-rom-props.log', str(root / 'rom.log')).replace('/tmp/a9-crypto-rom', str(root / 'rom'))
                source = source.replace('/dev/block/', str(root / 'dev/block') + '/').replace('[ -b "$device" ]', '[ -f "$device" ]').replace('/system/bin/resetprop', 'resetprop')
                source = source.replace('umask 077', functions + '\numask 077')
                script = root / 'program'; script.write_text(source)
                result = run([*SHELL, script], env=dict(os.environ, FIXTURE=t, SLOT=slot))
                self.assertEqual(result.returncode == 0, passes, result.stderr + (root / 'rom.log').read_text())
                props = {p.name:p.read_text().strip() for p in (root / 'props').iterdir()}
                self.assertEqual(props['twrp.a9.crypto_rom_props'], 'ready' if passes else 'failed')
                if passes:
                    self.assertEqual(props['twrp.a9.rom.release'], release)
                    self.assertEqual(props['twrp.a9.rom.sdk'], sdk); self.assertEqual(props['ro.build.version.sdk'], '32')
                    self.assertEqual(props['twrp.a9.rom.slot'], slot)
                    self.assertEqual(props['twrp.a9.rom.security_patch'], patch)
                    self.assertEqual(props['twrp.a9.rom.vendor_patch'], vpatch)
                    self.assertEqual((root / 'calls').read_text().count('unmount'), 2)
                self.assertEqual(hashes, {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / 'images').rglob('*') if p.is_file()})

    def staged_tree(self, root):
        for name in ('recovery/tools','recovery/patches','recovery/root/system/bin','recovery/root/system/etc'):
            (root / name).mkdir(parents=True)
        for name in ('BoardConfig.mk','recovery/core-patch.json','recovery/patches/0001-a9-commit-data-checkpoint.patch',
                     'recovery/tools/prepare-core.py','recovery/tools/stage-owner-helper.py'):
            shutil.copyfile(ROOT / name, root / name)
        helper = root / 'helper'; raw = bytearray(120); raw[:6] = b'\x7fELF\x02\x01'
        struct.pack_into('<H', raw, 18, 183); struct.pack_into('<Q', raw, 32, 64); struct.pack_into('<HH', raw, 54, 56, 1)
        helper.write_bytes(raw)
        receipt = root / 'receipt.json'; receipt.write_text(json.dumps(dict(source_commit='86439cb24cc649878a477112f4534209ea6f17c9',
                         native_self_test='PASS',helper_sha256=hashlib.sha256(raw).hexdigest())))
        return helper, receipt

    def test_4_helper_staging_and_hash_refusal(self):
        with tempfile.TemporaryDirectory(prefix='a9-stage-') as t:
            root = Path(t); helper, receipt = self.staged_tree(root)
            tool = root / 'recovery/tools/stage-owner-helper.py'
            self.assertNotEqual(run(['python3', tool, '--check']).returncode, 0)
            result = run(['python3', tool, '--helper', helper, '--receipt', receipt]); self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(run(['python3', tool, '--check']).returncode, 0)
            (root / 'recovery/root/system/bin/a9-owner-lp').write_bytes(b'corrupt')
            self.assertNotEqual(run(['python3', tool, '--check']).returncode, 0)
            receipt.write_text('{}')
            self.assertNotEqual(run(['python3', tool, '--helper', helper, '--receipt', receipt]).returncode, 0)

    def test_5_build_requires_core_and_helper(self):
        with tempfile.TemporaryDirectory(prefix='a9-make-') as t:
            root = Path(t); tree = root / 'device/hisense/HLTE556N'; tree.mkdir(parents=True)
            helper, receipt = self.staged_tree(tree)
            core = root / 'bootable/recovery'; core_copy(core)
            (root / 'Makefile').write_text('include device/hisense/HLTE556N/BoardConfig.mk\nall:; @echo CONFIG_OK\n')
            env = dict(os.environ); env.pop('LD_LIBRARY_PATH', None)
            self.assertNotEqual(run([ARGS.make, '--no-print-directory'], cwd=root, env=env).returncode, 0)
            self.assertEqual(prepare(core, tree=tree).returncode, 0)
            self.assertNotEqual(run([ARGS.make, '--no-print-directory'], cwd=root, env=env).returncode, 0)
            result = run(['python3', tree / 'recovery/tools/stage-owner-helper.py', '--helper', helper, '--receipt', receipt])
            self.assertEqual(result.returncode, 0, result.stderr)
            result = run([ARGS.make, '--no-print-directory'], cwd=root, env=env)
            self.assertEqual(result.returncode, 0, result.stderr); self.assertIn('CONFIG_OK', result.stdout)
        rc = (ROOT / 'recovery/root/init.recovery.qcom.rc').read_text()
        self.assertNotIn('start a9-usb-deadline', rc)
        self.assertFalse((ROOT / 'recovery/root/system/bin/a9-usb-deadline.sh').exists())


if __name__ == '__main__':
    unittest.main(argv=[__file__, *REMAINING], verbosity=2)
