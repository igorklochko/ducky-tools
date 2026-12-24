#!/usr/bin/env python3
# Copyright 2026 Igor Klochko
# SPDX-License-Identifier: GPL-3.0-or-later
# Offline checks of a built one2tkl_nl firmware. Never touches USB.
# Usage: emulate_boot.py FIRMWARE.elf FIRMWARE.bin STOCK_US.bin KEYBOARD.json NM
import sys,struct,subprocess,json
from unicorn import *
from unicorn.arm_const import *
elf,binf,stock,kj,nm=sys.argv[1:6]
fw=open(binf,'rb').read(); st=open(stock,'rb').read(); B=0x3200
sym={l.split()[2]:int(l.split()[0],16) for l in subprocess.check_output([nm,elf],text=True).splitlines() if len(l.split())==3}
ok=True
def check(n,c):
    global ok; ok&=bool(c); print('PASS' if c else 'FAIL',n)
sp,rst=struct.unpack_from('<2I',fw)
check(f'stack {sp:#x} inside RAM below 0x20003fe0',0x20000000<sp<=0x20003fe0)
v=struct.unpack_from('<48I',fw)
check('all vectors are Thumb addresses inside the image',all(x&1 and B<=x<B+len(fw) for x in v[1:]if x not in(0,0xffffffff)))
check('vector table at 0x3200',sym['_vectors']==B)
check(f'image size {len(fw)} <= stock {len(st)}',len(fw)<=len(st))
check('all linked RAM ends at or below 0x20003fe0',max(a for n,a in sym.items() if 0x20000000<=a<0x20010000)<=0x20003fe0)
k=json.load(open(kj)); pins=k['matrix_pins']; t=lambda p:(ord(p[0])-65,int(p[1:]))
check('row pins equal stock table',[tuple(st[0x9dee-B+2*i:][:2]) for i in range(8)]==[t(p) for p in pins['rows']])
check('column pins equal stock table',[tuple(st[0x9dfe-B+2*i:][:2]) for i in range(16)]==[t(p) for p in pins['cols']])
GP=0x400b0000
def run(count=None,magic=True,esc=False,bootword=0x55aafaf0,stuck=False):
    u=Uc(UC_ARCH_ARM,UC_MODE_THUMB|UC_MODE_MCLASS); u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M0)
    u.mem_map(0,0x20000); u.mem_write(B,fw); u.mem_map(0x20000000,0x4000)
    regs={}; res={'reset':None,'wdt':[],'hi':[],'feeds':0}
    if count is not None:
        u.mem_write(0x20003fe0,struct.pack('<II',0xD0C4B007 if magic else 0x12345678,count))
    u.mem_write(0x20003ffc,struct.pack('<I',bootword))
    def rd(uc,off,sz,base):
        a=base+off
        if a==0x40088008: return 0x3f            # clocks ready
        if a==0x4006a108: return 0x27            # backup domain ready
        if a==0x4008810c: return 0               # peripheral reset done
        if a==GP+0x4000+0x1c:                    # port C inputs
            v=0xffff; out=regs.get(GP+0x4020,0); d=regs.get(GP+0x4000,0)
            if (esc and d>>13&1 and not out>>13&1) or stuck: v&=~(1<<4)
            return v
        return regs.get(a,0)
    def wr(uc,off,sz,val,base):
        a=base+off
        for p in range(4):
            g=GP+p*0x2000
            if a==g+0x24: regs[g+0x20]=regs.get(g+0x20,0)|val; return
            if a==g+0x28: regs[g+0x20]=regs.get(g+0x20,0)&~val; return
        if a==0x40068000: res['feeds']+=1
        if 0x40068000<=a<0x40068010 and a!=0x40068000: res['wdt'].append((hex(a),hex(val)))
        regs[a]=val
    u.mmio_map(0x40000000,0x100000,lambda c,o,s,b:rd(c,o,s,0x40000000),None,lambda c,o,s,v,b:wr(c,o,s,v,0x40000000),None)
    def sr(c,o,s,b): return regs.get(0xe000e000+o,0)
    def sw(c,o,s,v,b):
        regs[0xe000e000+o]=v
        if o==0xd0c: res['reset']=v; c.emu_stop()
    u.mmio_map(0xe000e000,0x1000,sr,None,sw,None)
    u.hook_add(UC_HOOK_MEM_WRITE,lambda c,t,a,s,v,d:res['hi'].append(a),begin=0x20003fe0,end=0x20003fff)
    u.reg_write(UC_ARM_REG_SP,sp)
    stop=sym['main']&~1; res['main']=False
    def code(c,a,s,d): res['main']=True; c.emu_stop()
    u.hook_add(UC_HOOK_CODE,code,begin=stop,end=stop)
    # Reaching main is before halInit, so run boardInit separately afterwards.
    u.emu_start(rst,0xfffffffe,timeout=15*UC_SECOND_SCALE)
    if res['main']:
        end=0x1f000; u.mem_write(end,b'\xfe\xe7')
        for f,a in(('_pal_lld_init',sym['pal_default_config']),('boardInit',0)):
            u.reg_write(UC_ARM_REG_R0,a); u.reg_write(UC_ARM_REG_LR,end|1)
            u.emu_start(sym[f]|1,end,timeout=20*UC_SECOND_SCALE)
            if res['reset']: break
    res['boot']=struct.unpack('<I',u.mem_read(0x20003ffc,4))[0]
    res['count']=struct.unpack('<I',u.mem_read(0x20003fe4,4))[0]; res['regs']=regs
    return res
STAY=0x55aafaf5
r=run()
check('cold boot reaches main and boardInit without reset',r['main'] and r['reset'] is None)
check('cold boot leaves boot word alone',r['boot']==0x55aafaf0)
check('only the two counter words are written in reserved RAM',set(r['hi'])<={0x20003fe0,0x20003fe4})
check('watchdog programmed with stock values',r['wdt'][:2]==[('0x40068008','0x5fff'),('0x40068004','0x1a7d0')])
check('interrupt table register = 0x3200',r['regs'].get(0xe000ed08)==B)
check('PLL uses internal oscillator, x6',r['regs'].get(0x40088000,0)>>8&1==1 and r['regs'].get(0x40088018,0)>>23&63==6)
cfg={p:(r['regs'].get(0x40022020+p*8,0),r['regs'].get(0x40022024+p*8,0)) for p in range(4)}
check('every matrix pin is in GPIO mode with pull-up',all((cfg[p][n//8]>>(n%8*4)&15)==1 and r['regs'].get(GP+p*0x2000+8,0)>>n&1 for p,n in map(t,pins['rows']+pins['cols'])))
for c in(0,1,2): check(f'boot after {c} failures still starts normally',(lambda x:x['main'] and x['reset'] is None and x['count']==c+1)(run(count=c)))
r=run(count=3); check('4th boot after 3 failures goes to bootloader',not r['main'] and r['reset']==0x05fa0004 and r['boot']==STAY and r['count']==0)
r=run(count=99,magic=False); check('random RAM at power-on is not counted as failures',r['main'] and r['reset'] is None)
r=run(esc=True); check('Esc held at power-on goes to bootloader',r['reset']==0x05fa0004 and r['boot']==STAY)
r=run(stuck=True); check('a row stuck low is not mistaken for Esc',r['reset'] is None)
print('ALL PASS' if ok else 'FAILURES'); sys.exit(not ok)
