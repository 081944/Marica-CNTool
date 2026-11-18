"""Build a verified Chinese text + shared DRAM subtitle BIN/CUE.
All generated files are staged explicitly so historical build experiments
cannot silently enter the image. Translation worksheets remain read-only.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from image_writeback import discover_edits,verify_images

ROOT=Path(__file__).resolve().parents[1]
PAYLOAD='work/build/voice-subtitle-assets/payload.bin'


def run(title,args):
    print(f'\n=== {title} ===',flush=True)
    subprocess.run([sys.executable,*args],cwd=ROOT,check=True)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--skip-checks',action='store_true',help='skip original extraction audit only')
    ap.add_argument('--out-dir',type=Path,default=ROOT/'work/build/final')
    a=ap.parse_args()
    (ROOT/'work/build/reports').mkdir(parents=True,exist_ok=True)
    image_edits=discover_edits()
    run('Image edit validation',['tools/validate-image-edits.py','--json','work/build/reports/release-image-validation.json'])
    run('Image codec regression tests',['tools/test-image-codecs.py'])
    run('Assemble game text',['tools/assemble-translations.py','--require-complete'])
    run('Assemble voice subtitles',['tools/assemble-voice-subtitles.py'])
    run('Shared glyph plan',['tools/build-font-plan.py'])
    run('Shared Chinese font',['tools/build-chinese-font.py'])
    run('DRAM assets and runtime',['tools/build-voice-subtitle-assets.py','--require-complete'])
    with (ROOT/'work/text/catalog/text-catalog.csv').open(encoding='utf-8-sig',newline='') as f:
        catalog=list(csv.DictReader(f))
    sources={r['source'] for r in catalog}
    # Regenerate known text modules from untouched sources before applying edits.
    image_sources={r['source'] for r in image_edits}
    for rel in sorted(sources|image_sources|{'BOOT.BIN'}):
        dest=ROOT/'work/build/japan'/rel;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/'unpacked/japan'/rel,dest)
    run('Complete text writeback',['tools/import-complete-text.py'])
    run('Ordinary image writeback',['tools/import-images.py','--report','work/build/reports/release-image-import.csv'])
    run('Supplemental image writeback',['tools/supplemental-images.py','import'])
    run('Native DRAM font and subtitle hooks',['tools/patch-shared-runtime.py'])
    run('Boot transport',['tools/patch-dram-loader.py','--payload',PAYLOAD])
    run('SH-2 transport tests',['tools/test-dram-cd-loader.py'])
    run('SH-2 subtitle lookup and renderer tests',['tools/test-shared-runtime.py'])
    stage=ROOT/'work/build/release-staging/japan'
    allowed=sources|image_sources|{'BOOT.BIN'}
    for p in stage.rglob('*'):
        if p.is_file() and p.relative_to(stage).as_posix() not in allowed:
            raise RuntimeError(f'Unexpected stale file in release staging: {p}')
    for rel in sorted(allowed):
        dest=stage/rel;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/'work/build/japan'/rel,dest)
    image_report=verify_images(lambda source:(stage/source).read_bytes(),ROOT/'work/build/reports/release-image-status.json')
    image_report['included']=len(image_edits)
    (ROOT/'work/build/reports/release-image-status.json').write_text(json.dumps(image_report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    if not a.skip_checks:
        run('Original asset audit',['tools/check-assets.py'])
    final=a.out_dir.resolve()
    run('Disc image',['tools/build-disc-image.py','--build-dir','work/build/release-staging/japan','--dram-payload',PAYLOAD,'--out-dir',str(final)])
    run('Final image readback',['tools/verify-disc-build.py','--out-dir',str(final)])
    from saturn_iso import SaturnDisc,clean_name
    with SaturnDisc(final/'Marica-CN.cue') as disc:
        by_rel={clean_name(e.path.lstrip('/')):e for e in disc.files()}
        verify_images(lambda source:disc.read(by_rel[source]),final/'image-readback.json')
    checksums=[]
    for name in ('Marica-CN.bin','Marica-CN.cue'):
        with (final/name).open('rb') as f:
            h=hashlib.file_digest(f,'sha256').hexdigest()
        print(f'{h}  {name}')
        checksums.append(f'{h}  {name}')
    (final/'SHA256SUMS.txt').write_text('\n'.join(checksums)+'\n',encoding='utf-8')
    print(f'Built: {final / "Marica-CN.cue"} (4 MiB DRAM required).')


if __name__=='__main__':main()
