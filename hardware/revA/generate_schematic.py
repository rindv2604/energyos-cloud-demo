"""Generate a *functional* KiCad RevA schematic from confirmed firmware GPIOs.

Pin numbers of the custom module symbols are LOGICAL identifiers, not physical
terminal positions or PCB pad numbers. Those symbols have no footprint until
the actual purchased modules have been measured and their terminals verified.
"""
from pathlib import Path
import uuid

ROOT = Path(__file__).resolve().parent
PROJECT = "EnergyOS_IoT_RevA"
SHEET = str(uuid.uuid4())
def uid(): return str(uuid.uuid4())
def q(s): return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"') + '"'
def fmt(n): return f"{n:.3f}".rstrip("0").rstrip(".")

# pin name, logical pin identifier, electrical type, net; None => pending/open
devices = [
    ("U1", "ESP32_CP2102_LOGICAL", 80, 90, [
        ("VIN_5V", "VIN_LOG", "power_in", "5V_ISOLATED"),
        ("GND", "GND_LOG", "power_in", "GND_DC"),
        ("GPIO16_RX", "GPIO16", "input", "PZEM_TX_TO_ESP16"),
        ("GPIO17_TX", "GPIO17", "output", "ESP17_TO_PZEM_RX"),
        ("GPIO26_RELAY", "GPIO26", "output", "RELAY_CTL_ACTIVE_LOW"),
        ("GPIO18_SCK", "GPIO18", "output", "TFT_SCK"),
        ("GPIO23_MOSI", "GPIO23", "output", "TFT_MOSI"),
        ("GPIO5_CS", "GPIO5", "output", "TFT_CS"),
        ("GPIO21_DC", "GPIO21", "output", "TFT_DC"),
        ("GPIO22_RST", "GPIO22", "output", "TFT_RST"),
        ("GPIO32_ON", "GPIO32", "input", "BUTTON_ON"),
        ("GPIO33_OFF", "GPIO33", "input", "BUTTON_OFF"),
        ("GPIO2_LED", "GPIO2", "output", "LED_CTL"),
        ("GPIO25_BUZZER", "GPIO25", "output", "BUZZER_CTL_TBD"),
    ]),
    ("M1", "PZEM004T_V3_100A_FUNCTIONAL", 145, 72, [
        ("5V", "5V_FUNC", "power_in", "5V_ISOLATED"),
        ("GND", "GND_FUNC", "power_in", "GND_DC"),
        ("TX_TTL", "TX_FUNC", "output", "PZEM_TX_RAW"),
        ("RX_TTL", "RX_FUNC", "input", "ESP17_TO_PZEM_RX"),
    ]),
    ("K1", "RELAY_RY_RL5V101_FUNCTIONAL", 225, 58, [
        ("VCC", "VCC_FUNC", "power_in", "5V_ISOLATED"),
        ("GND", "GND_FUNC", "power_in", "GND_DC"),
        ("IN1", "IN_FUNC", "input", "RELAY_CTL_ACTIVE_LOW"),
    ]),
    ("PS1", "HLK_PM01_FUNCTIONAL", 225, 110, [
        ("+5V", "VO_FUNC", "power_out", "5V_ISOLATED"),
        ("0V", "GND_FUNC", "power_out", "GND_DC"),
    ]),
    ("J1", "RELAY_HARNESS_1X03", 300, 53, [
        ("1_VCC", "1", "passive", "5V_ISOLATED"),
        ("2_IN", "2", "passive", "RELAY_CTL_ACTIVE_LOW"),
        ("3_GND", "3", "passive", "GND_DC"),
    ]),
    ("J2", "PZEM_HARNESS_1X04", 300, 86, [
        ("1_5V", "1", "passive", "5V_ISOLATED"),
        ("2_GND", "2", "passive", "GND_DC"),
        ("3_PZEM_TX_RAW", "3", "passive", "PZEM_TX_RAW"),
        ("4_PZEM_RX", "4", "passive", "ESP17_TO_PZEM_RX"),
    ]),
    ("J3", "HLK_DC_OUTPUT_1X02", 300, 118, [
        ("1_5V", "1", "passive", "5V_ISOLATED"),
        ("2_GND", "2", "passive", "GND_DC"),
    ]),
    ("DS1", "ST7735S_8PIN_FUNCTIONAL", 145, 128, [
        ("VDD_TBD", "VDD_FUNC", "power_in", None),
        ("GND", "GND_FUNC", "power_in", "GND_DC"),
        ("SCL", "SCK_FUNC", "input", "TFT_SCK"),
        ("SDA", "MOSI_FUNC", "input", "TFT_MOSI"),
        ("CS", "CS_FUNC", "input", "TFT_CS"),
        ("DC", "DC_FUNC", "input", "TFT_DC"),
        ("RST", "RST_FUNC", "input", "TFT_RST"),
        ("BLK_TBD", "BLK_FUNC", "power_in", None),
    ]),
    ("S1", "BUTTON_B3F4055_FUNCTIONAL", 35, 173, [
        ("GPIO_SIDE", "1", "passive", "BUTTON_ON"),
        ("GND_SIDE", "2", "passive", "GND_DC"),
    ]),
    ("S2", "BUTTON_B3F4055_FUNCTIONAL", 80, 173, [
        ("GPIO_SIDE", "1", "passive", "BUTTON_OFF"),
        ("GND_SIDE", "2", "passive", "GND_DC"),
    ]),
    ("R1", "LED_RESISTOR_330R_PROPOSED", 145, 170, [
        ("GPIO_SIDE", "1", "passive", "LED_CTL"),
        ("ANODE_SIDE", "2", "passive", "LED_ANODE"),
    ]),
    ("D1", "LED_RED_5MM_FUNCTIONAL", 190, 170, [
        ("ANODE", "2", "passive", "LED_ANODE"),
        ("CATHODE", "1", "passive", "GND_DC"),
    ]),
    ("BZ1", "TMB12A05_FUNCTIONAL", 235, 170, [
        ("PIN1_TBD", "1", "passive", "BZ1_PIN1_TBD"),
        ("PIN2_TBD", "2", "passive", "BZ1_PIN2_TBD"),
    ]),
]

def pin_y(i, total): return (total - 1) * 2.54 - i * 5.08
footprints={
    'BUTTON_B3F4055_FUNCTIONAL':'EnergyOS:SW_SPST_Omron_B3F-40xx',
    'LED_RESISTOR_330R_PROPOSED':'EnergyOS:R_Axial_DIN0207_L6.3mm_D2.5mm_P7.62mm_Horizontal',
    'LED_RED_5MM_FUNCTIONAL':'EnergyOS:LED_D5.0mm',
    'RELAY_HARNESS_1X03':'EnergyOS:JST_XH_B3B-XH-A_1x03_P2.50mm_Vertical',
    'PZEM_HARNESS_1X04':'EnergyOS:JST_XH_B4B-XH-A_1x04_P2.50mm_Vertical',
    'HLK_DC_OUTPUT_1X02':'EnergyOS:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical',
    'TMB12A05_FUNCTIONAL':'EnergyOS:Buzzer_12x9.5RM7.6',
}
OFFBOARD={"PZEM004T_V3_100A_FUNCTIONAL", "RELAY_RY_RL5V101_FUNCTIONAL", "HLK_PM01_FUNCTIONAL"}
def symbol_def(value, pins):
    n=len(pins); top=(n-1)*2.54+2.54; bottom=-top
    body=f'(rectangle (start -10.16 {fmt(top)}) (end 10.16 {fmt(bottom)}) (stroke (width 0.254) (type default)) (fill (type background)))'
    pp=[]
    for i,(name,number,kind,_) in enumerate(pins):
        pp.append(f'(pin {kind} line (at -12.7 {fmt(pin_y(i,n))} 0) (length 2.54) (name {q(name)} (effects (font (size 1.016 1.016)))) (number {q(number)} (effects (font (size 1.016 1.016)))))')
    return f'''(symbol "EnergyOS:{value}" (pin_names (offset 1.016)) (in_bom yes) (on_board {"no" if value in OFFBOARD else "yes"})
        (property "Reference" "U" (at 0 {fmt(top+2.54)} 0) (effects (font (size 1.27 1.27))))
        (property "Value" {q(value)} (at 0 {fmt(bottom-2.54)} 0) (effects (font (size 1.016 1.016))))
        (property "Footprint" {q(footprints.get(value,''))} (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
        (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
        (symbol "{value}_0_1" {body})
        (symbol "{value}_1_1" {' '.join(pp)}))'''

lib=[]; seen=set()
for _,value,_,_,pins in devices:
    if value not in seen: lib.append(symbol_def(value,pins)); seen.add(value)
items=[]
for ref,value,cx,cy,pins in devices:
    cx=round(cx/1.27)*1.27; cy=round(cy/1.27)*1.27
    n=len(pins); symuid=uid()
    props=f'''(property "Reference" {q(ref)} (at {fmt(cx)} {fmt(cy-(n-1)*2.54-6)} 0) (effects (font (size 1.27 1.27))))
              (property "Value" {q('330R' if ref=='R1' else value)} (at {fmt(cx)} {fmt(cy+(n-1)*2.54+6)} 0) (effects (font (size 0.95 0.95))))
              (property "Footprint" {q(footprints.get(value,''))} (at {fmt(cx)} {fmt(cy)} 0) (effects (font (size 1.016 1.016)) (hide yes)))'''
    pin_instances=' '.join(f'(pin {q(number)} (uuid {q(uid())}))' for _,number,_,_ in pins)
    items.append(f'''(symbol (lib_id "EnergyOS:{value}") (at {fmt(cx)} {fmt(cy)} 0) (unit 1)
        (in_bom yes) (on_board {"no" if value in OFFBOARD else "yes"}) (dnp no) (uuid {q(symuid)}) {props} {pin_instances}
        (instances (project {q(PROJECT)} (path "/{SHEET}" (reference {q(ref)}) (unit 1)))))''')
    for i,(_,number,_,net) in enumerate(pins):
        if net is None: continue
        py=cy-pin_y(i,n); x1=cx-12.7; x2=cx-17.78
        items.append(f'(wire (pts (xy {fmt(x1)} {fmt(py)}) (xy {fmt(x2)} {fmt(py)})) (stroke (width 0) (type default)) (uuid {q(uid())}))')
        items.append(f'(label {q(net)} (at {fmt(x2)} {fmt(py)} 0) (effects (font (size 1.016 1.016)) (justify right bottom)) (uuid {q(uid())}))')

notes=[
    'LOW VOLTAGE CONTROL PCB ONLY - M1 K1 PS1 are external modules; no AC on this PCB',
    'J1/J2/J3 pin numbers are PCB connector pads, not external module terminal order',
    'ESP32 GPIOs from MicroPython config.py; GPIO19 MISO initialized in display.py but TFT has no MISO wire',
    'PZEM TX RAW is NOT joined to GPIO16 until voltage and level adaptation verified',
    'AC input, relay contacts, CT and socket belong in separate AC wiring document',
    'TFT VDD/BLK and buzzer driver open deliberately pending exact module data',
    'HLK DC output nominal 5V 0.6A; total current budget pending measurement',
]
for i,s in enumerate(notes):
    items.append(f'(text {q(s)} (at 145 {fmt(208+i*5.08)} 0) (effects (font (size 1.016 1.016))) (uuid {q(uid())}))')

content=f'''(kicad_sch (version 20250114) (generator "eeschema") (uuid {q(SHEET)}) (paper "A3")
  (title_block (title "EnergyOS IoT RevA low-voltage controller") (rev "A - DEVELOPMENT")
      (comment 1 "External modules via J1 J2 J3; NO AC on controller PCB"))
  (lib_symbols {' '.join(lib)})
  {' '.join(items)}
  (sheet_instances (path "/" (page "1")))
  (embedded_fonts no)
)'''
(ROOT / f'{PROJECT}.kicad_sch').write_text(content,encoding='utf-8')
(ROOT/'EnergyOS.kicad_sym').write_text(
    '(kicad_symbol_lib (version 20231120) (generator "kicad_symbol_editor") '\
    +' '.join(x.replace('symbol "EnergyOS:', 'symbol "', 1) for x in lib)+')',
    encoding='utf-8')
(ROOT/'sym-lib-table').write_text(
    '(sym_lib_table (lib (name "EnergyOS") (type "KiCad") '
    '(uri "${KIPRJMOD}/EnergyOS.kicad_sym") (options "") (descr "RevA functional symbols")))',
    encoding='utf-8')
print('symbols',len(devices),'wires',sum(1 for x in items if x.startswith('(wire')))
