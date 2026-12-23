"""Build the separate low-voltage control PCB or an archived concept layout.

This is a development board file. Module footprints that depend on physical
measurements are intentionally absent; the schematic-parity DRC must report
those gaps. No AC copper is generated.
"""
from pathlib import Path
import re
import sys
import csv
import pcbnew as p

root=Path(__file__).resolve().parent
lib=root/'EnergyOS.pretty'
concept='--concept' in sys.argv
board=p.BOARD()
schematic=(root/'EnergyOS_IoT_RevA.kicad_sch').read_text(encoding='utf-8')
sheet_uuid=re.search(r'^\(kicad_sch.*?\(uuid "([^"]+)"\)',schematic,re.S).group(1)
symbol_uuids={ref:uid for uid,ref in re.findall(
    r'\(symbol \(lib_id "EnergyOS:[^"]+"\).*?\(uuid "([^"]+)"\).*?\(property "Reference" "([^"]+)"',
    schematic,re.S)}
def mm(v):return p.FromMM(v)
def at(x,y):return p.VECTOR2I(mm(x),mm(y))
def edge(x1,y1,x2,y2):
    s=p.PCB_SHAPE(board);s.SetShape(p.SHAPE_T_SEGMENT);s.SetStart(at(x1,y1));s.SetEnd(at(x2,y2));s.SetLayer(p.Edge_Cuts);s.SetWidth(mm(.05));board.Add(s)
for a,b,c,d in [(20,20,200,20),(200,20,200,140),(200,140,20,140),(20,140,20,20)]:edge(a,b,c,d)
def text(s,x,y,layer=p.Cmts_User):
    t=p.PCB_TEXT(board);t.SetText(s);t.SetPosition(at(x,y));t.SetLayer(layer);t.SetTextSize(at(1.2,1.2));t.SetTextThickness(mm(.18));board.Add(t)
def fp(folder,name,ref,value,x,y):
    f=p.FootprintLoad(str(lib),name)
    if f is None:raise RuntimeError(name)
    f.SetReference(ref);f.SetValue(value);f.SetPosition(at(x,y))
    f.SetFPIDAsString('EnergyOS:'+name)
    f.SetPath(p.KIID_PATH('/'+sheet_uuid+'/'+symbol_uuids[ref]))
    board.Add(f)
    return f
def net(name):
    name='/'+name
    n=board.FindNet(name)
    if n is None:
        n=p.NETINFO_ITEM(board,name);board.Add(n)
    return n
def assign(f,pin,name):
    for pad in f.Pads():
        if pad.GetNumber()==str(pin):pad.SetNet(net(name))
def track(name,pts,width=.4,layer=p.F_Cu):
    for (x1,y1),(x2,y2) in zip(pts,pts[1:]):
        t=p.PCB_TRACK(board);t.SetStart(at(x1,y1));t.SetEnd(at(x2,y2));t.SetLayer(layer);t.SetWidth(mm(width));t.SetNet(net(name));board.Add(t)

concept_pins={
    'U1': [('VIN_LOG','5V_ISOLATED'),('GND_LOG','GND_DC'),('GPIO16','PZEM_TX_TO_ESP16'),('GPIO17','ESP17_TO_PZEM_RX'),('GPIO26','RELAY_CTL_ACTIVE_LOW'),('GPIO18','TFT_SCK'),('GPIO23','TFT_MOSI'),('GPIO5','TFT_CS'),('GPIO21','TFT_DC'),('GPIO22','TFT_RST'),('GPIO32','BUTTON_ON'),('GPIO33','BUTTON_OFF'),('GPIO2','LED_CTL'),('GPIO25','BUZZER_CTL_TBD')],
    'M1': [('5V_FUNC','5V_ISOLATED'),('GND_FUNC','GND_DC'),('TX_FUNC','PZEM_TX_TO_ESP16'),('RX_FUNC','ESP17_TO_PZEM_RX'),('L_FUNC','AC_L_SENSE_TBD'),('N_FUNC','AC_N_SENSE_TBD'),('CT_A_FUNC','CT_A'),('CT_B_FUNC','CT_B')],
    'K1': [('VCC_FUNC','5V_ISOLATED'),('GND_FUNC','GND_DC'),('IN_FUNC','RELAY_CTL_ACTIVE_LOW'),('COM_FUNC','AC_L_PROTECTED'),('NO_FUNC','AC_L_SWITCHED'),('NC_FUNC',None)],
    'PS1':[('L_FUNC','AC_L_PROTECTED'),('N_FUNC','AC_N_PROTECTED'),('VO_FUNC','5V_ISOLATED'),('GND_FUNC','GND_DC')],
    'DS1':[('VDD_FUNC',None),('GND_FUNC','GND_DC'),('SCK_FUNC','TFT_SCK'),('MOSI_FUNC','TFT_MOSI'),('CS_FUNC','TFT_CS'),('DC_FUNC','TFT_DC'),('RST_FUNC','TFT_RST'),('BLK_FUNC',None)],
    'BZ1':[('1_FUNC',None),('2_FUNC',None)],
    'T1':[('A_FUNC','CT_A'),('B_FUNC','CT_B')],
    'X1':[('L_FUNC','AC_L_SWITCHED'),('N_FUNC','AC_N_PROTECTED'),('PE_FUNC',None)],
}
pad_rows=[]
def mechanical_placeholder(ref,title,x,y,w,h):
    # These SMD pads are logical connection nodes on the concept drawing.
    # Their order/coordinates are NOT a socket/header footprint for the module.
    name='ESTIMATE_'+ref
    pins=concept_pins[ref]
    pitch=min(2.54,(h-7)/max(1,len(pins)-1))
    pad_x=-w/2+2.5
    pad_sexp=[]
    for i,(pin,netname) in enumerate(pins):
        pad_y=(i-(len(pins)-1)/2)*pitch
        if ref in ('U1','DS1','M1','K1'):
            pad_sexp.append(f'(pad "{pin}" thru_hole circle (at {pad_x:.3f} {pad_y:.3f}) (size 1.8 1.8) (drill 0.9) (layers "*.Cu" "*.Mask"))')
        else:
            pad_sexp.append(f'(pad "{pin}" smd rect (at {pad_x:.3f} {pad_y:.3f}) (size 1.6 1.1) (layers "F.Cu" "F.Paste" "F.Mask"))')
        pad_rows.append((ref,title,pin,netname or 'OPEN_TBD',f'{x+pad_x:.3f}',f'{y+pad_y:.3f}','CONCEPT ONLY - not physical pin order'))
    body=f'''(footprint "{name}" (version 20241229) (generator "pcbnew") (layer "F.Cu")
      (descr "ESTIMATE ONLY - SMD nodes are logical pins, not module socket positions")
      (property "Reference" "REF**" (at 0 {-h/2-1.5}) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))
      (property "Value" "{title}" (at 0 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))
      (fp_rect (start {-w/2} {-h/2}) (end {w/2} {h/2}) (stroke (width 0.2) (type solid)) (fill none) (layer "F.SilkS"))
      (fp_text user "{title}" (at 3 -2) (layer "F.SilkS") (effects (font (size 1.1 1.1) (thickness 0.15))))
      (fp_text user "PIN ORDER TBD" (at 3 2) (layer "F.SilkS") (effects (font (size 0.9 0.9) (thickness 0.13)))))'''
    body=body[:-1]+'\n'+ '\n'.join(pad_sexp)+')'
    (lib/(name+'.kicad_mod')).write_text(body,encoding='utf-8')
    f=fp('',name,ref,title,x,y)
    for pin,netname in pins:
        if netname: assign(f,pin,netname)
    return f

# Only PCB-mounted parts with a defensible stock footprint family.
j1=fp('','JST_XH_B3B-XH-A_1x03_P2.50mm_Vertical','J1','RELAY_HARNESS_1X03',42,45)
j2=fp('','JST_XH_B4B-XH-A_1x04_P2.50mm_Vertical','J2','PZEM_HARNESS_1X04',42,76)
j3=fp('','JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical','J3','HLK_DC_OUTPUT_1X02',42,108)
for conn,pins in [(j1,[(1,'5V_ISOLATED'),(2,'RELAY_CTL_ACTIVE_LOW'),(3,'GND_DC')]),
                  (j2,[(1,'5V_ISOLATED'),(2,'GND_DC'),(3,'PZEM_TX_RAW'),(4,'ESP17_TO_PZEM_RX')]),
                  (j3,[(1,'5V_ISOLATED'),(2,'GND_DC')])]:
    for pin,signal in pins: assign(conn,pin,signal)
track('5V_ISOLATED',[(42,45),(42,76),(42,108)],.6)
s1=fp('Button_Switch_THT.pretty','SW_SPST_Omron_B3F-40xx','S1','BUTTON_B3F4055_FUNCTIONAL',112,107)
s2=fp('Button_Switch_THT.pretty','SW_SPST_Omron_B3F-40xx','S2','BUTTON_B3F4055_FUNCTIONAL',139,107)
d1=fp('LED_THT.pretty','LED_D5.0mm','D1','LED_RED_5MM_FUNCTIONAL',162,105)
r1=fp('Resistor_THT.pretty','R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal','R1','330R',162,116)
bz1=fp('','Buzzer_12x9.5RM7.6','BZ1','TMB12A05_FUNCTIONAL',184,108)
assign(bz1,1,'BZ1_PIN1_TBD');assign(bz1,2,'BZ1_PIN2_TBD')
for sw,signal in [(s1,'BUTTON_ON'),(s2,'BUTTON_OFF')]:
    assign(sw,1,signal);assign(sw,2,'GND_DC')
assign(d1,1,'GND_DC');assign(d1,2,'LED_ANODE')
assign(r1,1,'LED_CTL');assign(r1,2,'LED_ANODE')
track('BUTTON_ON',[(112,107),(124.5,107)])
track('BUTTON_OFF',[(139,107),(151.5,107)])
track('GND_DC',[(112,112),(124.5,112),(139,112),(151.5,112),(155,112),(162,105)])
track('LED_ANODE',[(169.62,116),(169.62,110.08),(164.54,105)])

# Provisional B.Cu reference copper for the *local* low-voltage button/LED
# section only. It does not define the future AC/DC boundary or final rules.
zone=p.ZONE(board)
zone.SetLayer(p.B_Cu)
zone.SetNet(net('GND_DC'))
zone.SetLocalClearance(mm(.5))
zone.SetMinThickness(mm(.2))
outline=zone.Outline();outline.NewOutline()
for x,y in [(22,22),(198,22),(198,138),(22,138)]:
    outline.Append(at(x,y))
board.Add(zone)

text('EnergyOS RevA - LOW VOLTAGE ONLY - 180 x 120 mm DEV',110,26)
if not concept:
    text('ESP32 / TFT / buzzer seats pending module measurements',125,50)
    text('NO AC COPPER. J1 relay, J2 PZEM, J3 HLK DC OUT. DO NOT FABRICATE.',120,130)
    for label,x,y in [('J1 RELAY: 1 +5V  2 IN  3 GND',42,37),
                       ('J2 PZEM: 1 +5V  2 GND  3 TX RAW  4 RX',46,68),
                       ('J3 HLK DC: 1 +5V  2 GND',43,100)]:
        text(label,x,y,p.F_SilkS)

if concept:
    # Rough envelopes in millimetres for visual arrangement only. These are
    # not asserted as dimensions of the user's purchased modules.
    for args in [
        ('PS1','HLK-PM01',43,43,36,24),
        ('K1','RELAY',79,44,35,22),
        ('M1','PZEM-004T',43,88,36,55),
        ('T1','CT',79,79,28,29),
        ('X1','SOCKET',79,113,34,29),
        ('U1','ESP32 CP2102',127,58,35,55),
        ('DS1','ST7735S',174,58,39,54),
        ('BZ1','BUZZER',185,112,19,19),
    ]:
        mechanical_placeholder(*args)
    # Concept demonstration: five verified GPIO-to-display signals on B.Cu.
    # The two header positions themselves are still mechanical guesses.
    for signal,y in [('TFT_SCK',54.19),('TFT_MOSI',56.73),('TFT_CS',59.27),('TFT_DC',61.81),('TFT_RST',64.35)]:
        track(signal,[(112,y),(157,y)],.35,p.B_Cu)
    track('GND_DC',[(112,44.03),(149,44.03),(149,51.65),(157,51.65)],.35,p.B_Cu)
    # Further functional low-voltage links. Module pad positions remain guesses.
    track('BUTTON_ON',[(112,66.89),(102,66.89),(102,107),(112,107)],.35,p.B_Cu)
    track('BUTTON_OFF',[(112,69.43),(105,69.43),(105,98),(139,98),(139,107)],.35,p.B_Cu)
    track('LED_CTL',[(112,71.97),(155,71.97),(155,118),(162,118),(162,116)],.35,p.B_Cu)
    track('PZEM_TX_TO_ESP16',[(27.5,84.19),(96,84.19),(96,46.57),(112,46.57)],.35,p.B_Cu)
    track('ESP17_TO_PZEM_RX',[(27.5,86.73),(99,86.73),(99,49.11),(112,49.11)],.35,p.B_Cu)
    track('RELAY_CTL_ACTIVE_LOW',[(112,51.65),(104,51.65),(104,30),(60,30),(60,42.73),(64,42.73)],.35,p.F_Cu)
    with (root/'concept_logical_pad_coordinates.csv').open('w',newline='',encoding='utf-8-sig') as stream:
        writer=csv.writer(stream)
        writer.writerow(['Reference','Module','Symbol_pin_or_logical_pad','Net','PCB_X_mm','PCB_Y_mm','Status'])
        writer.writerows(pad_rows)
    text('AC / LOAD MODULE ENVELOPES - NO COPPER',60,23)
    text('LOW-VOLTAGE CONTROL - CONCEPT',145,23)
    text('LOGICAL PADS ONLY. NO AC COPPER. MEASURE PARTS BEFORE FABRICATION.',110,130)
    text('ALL MODULE OUTLINES AND PAD POSITIONS ARE ESTIMATES.',110,136)

out=root/('EnergyOS_IoT_RevA_concept.kicad_pcb' if concept else 'EnergyOS_IoT_RevA.kicad_pcb')
zones=p.ZONES();zones.push_back(zone)
if not p.ZONE_FILLER(board).Fill(zones):
    raise RuntimeError('KiCad GND zone fill failed')
p.SaveBoard(str(out),board)
print(out,'footprints',len(board.GetFootprints()),'tracks',len(board.GetTracks()),'zones',board.GetAreaCount())
