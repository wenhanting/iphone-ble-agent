#include <Arduino.h>
#include <NimBLEDevice.h>
#include <NimBLEHIDDevice.h>
#include <Preferences.h>
#include <atomic>
#include <errno.h>
#include "motion.h"

namespace {
constexpr char DEFAULT_NAME[]="iPhone-BLE-Agent";
char deviceName[25]="iPhone-BLE-Agent";
Stream* activePort=&Serial;
inline Stream& replyPort() { return activePort ? *activePort : static_cast<Stream&>(Serial); }
template <typename... Args>
void broadcastPrintf(const char* fmt, Args... args) {
    Serial.printf(fmt, args...);
    Serial0.printf(fmt, args...);
}
void broadcastPrintln(const char* s) {
    Serial.println(s);
    Serial0.println(s);
}
bool validBleName(const char* s) {
    if (!s) return false;
    size_t len=strlen(s);
    if (len<3 || len>24) return false;
    for (size_t i=0; i<len; ++i) {
        char c=s[i];
        bool ok=(c>='a' && c<='z') || (c>='A' && c<='Z') || (c>='0' && c<='9') || c=='-' || c=='_';
        if (!ok) return false;
    }
    return true;
}
constexpr int BUTTON=0;
constexpr uint16_t NONE=BLE_HS_CONN_HANDLE_NONE;
constexpr uint32_t ENC=1u<<16, SUB_MOUSE=1u<<17, SUB_KB=1u<<18;
constexpr uint32_t GENERATION=1u<<19;

std::atomic<uint32_t> linkState{NONE};
bool connected(uint32_t s) { return uint16_t(s)!=NONE; }
bool mouseReady(uint32_t s) { return connected(s) && (s&(ENC|SUB_MOUSE))==(ENC|SUB_MOUSE); }
bool kbReady(uint32_t s) { return connected(s) && (s&(ENC|SUB_KB))==(ENC|SUB_KB); }

NimBLECharacteristic* mouseInput=nullptr;
NimBLECharacteristic* kbInput=nullptr;
NimBLECharacteristic* kbOutput=nullptr;
NimBLEAdvertising* adv=nullptr;
bool hidConfigured=false;
Calibration cal;
Preferences settings;
bool haveStore=false;
uint8_t led=48;
uint32_t numReports=0, bootActions=0, successful=0;
DragAnchor anchor;
std::atomic<int> disconnectReason{0};

std::atomic<int> suspendState{-1}, protocolMode{1}, intervalUnits{0}, latency{0};
std::atomic<uint32_t> localTx{0}, localErrors{0}, controlWrites{0};
NimBLECharacteristic* modeChar=nullptr;

void connParams(NimBLEConnInfo& p) {
    intervalUnits.store(p.getConnInterval());
    latency.store(p.getConnLatency());
}

struct ControlEvents : NimBLECharacteristicCallbacks {
    void onWrite(NimBLECharacteristic* c,NimBLEConnInfo& p) override {
        if (uint16_t(linkState.load())!=p.getConnHandle()) return;
        auto v=c->getValue();
        if (v.size()!=1 || v[0]>1) return;
        if (c==modeChar) protocolMode.store(v[0]);
        else { suspendState.store(v[0]==0); ++controlWrites; }
    }
} controlEvents;

struct ServerEvents : NimBLEServerCallbacks {
    void onConnect(NimBLEServer* s, NimBLEConnInfo& p) override {
        if (connected(linkState.load())) { s->disconnect(p); return; }
        uint32_t epoch=(linkState.load() & ~(GENERATION-1))+GENERATION;
        suspendState.store(-1); protocolMode.store(1);
        modeChar->setValue(uint8_t(1));
        connParams(p);
        linkState.store(epoch | p.getConnHandle() | (p.isEncrypted()?ENC:0));
        if (!p.isEncrypted()) NimBLEDevice::startSecurity(p.getConnHandle());
    }
    void onConnParamsUpdate(NimBLEConnInfo& p) override {
        if (uint16_t(linkState.load())==p.getConnHandle()) connParams(p);
    }
    void onAuthenticationComplete(NimBLEConnInfo& p) override {
        if (uint16_t(linkState.load())!=p.getConnHandle()) return;
        if (p.isEncrypted()) linkState.fetch_or(ENC);
        else {
            linkState.fetch_and(~ENC);
            NimBLEDevice::getServer()->disconnect(p);
        }
    }
    void onDisconnect(NimBLEServer*, NimBLEConnInfo& p, int why) override {
        if (uint16_t(linkState.load())!=p.getConnHandle()) return;
        disconnectReason.store(why);
        linkState.store((linkState.load() & ~(GENERATION-1)) | NONE);
    }
} serverEvents;

struct MouseInputEvents : NimBLECharacteristicCallbacks {
    void onStatus(NimBLECharacteristic*,NimBLEConnInfo&,int code) override {
        if (!code) ++localTx;
        else ++localErrors;
    }
    void onSubscribe(NimBLECharacteristic*, NimBLEConnInfo& p, uint16_t mask) override {
        if (uint16_t(linkState.load())!=p.getConnHandle()) return;
        if (p.isEncrypted()) linkState.fetch_or(ENC);
        if (mask&1) linkState.fetch_or(SUB_MOUSE);
        else linkState.fetch_and(~SUB_MOUSE);
    }
} mouseInputEvents;

struct KbInputEvents : NimBLECharacteristicCallbacks {
    void onStatus(NimBLECharacteristic*,NimBLEConnInfo&,int code) override {
        if (!code) ++localTx;
        else ++localErrors;
    }
    void onSubscribe(NimBLECharacteristic*, NimBLEConnInfo& p, uint16_t mask) override {
        if (uint16_t(linkState.load())!=p.getConnHandle()) return;
        if (p.isEncrypted()) linkState.fetch_or(ENC);
        if (mask&1) linkState.fetch_or(SUB_KB);
        else linkState.fetch_and(~SUB_KB);
    }
} kbInputEvents;

// 标准复合 HID Report Map：
// Report ID 1 = 3键+XY+滚轮鼠标 (4 字节)
// Report ID 2 = 标准 6-key rollover 物理键盘 (8 字节输入 + 1 字节 LED 输出)
uint8_t comboReportMap[]={
    // --- Mouse (Report ID 1) ---
    0x05,0x01,        // Usage Page (Generic Desktop)
    0x09,0x02,        // Usage (Mouse)
    0xA1,0x01,        // Collection (Application)
    0x85,0x01,        //   Report ID (1)
    0x09,0x01,        //   Usage (Pointer)
    0xA1,0x00,        //   Collection (Physical)
    0x05,0x09,        //     Usage Page (Button)
    0x19,0x01,        //     Usage Minimum (1)
    0x29,0x03,        //     Usage Maximum (3)
    0x15,0x00,        //     Logical Minimum (0)
    0x25,0x01,        //     Logical Maximum (1)
    0x95,0x03,        //     Report Count (3)
    0x75,0x01,        //     Report Size (1)
    0x81,0x02,        //     Input (Data,Var,Abs)
    0x95,0x01,        //     Report Count (1)
    0x75,0x05,        //     Report Size (5)
    0x81,0x03,        //     Input (Const)
    0x05,0x01,        //     Usage Page (Generic Desktop)
    0x09,0x30,        //     Usage (X)
    0x09,0x31,        //     Usage (Y)
    0x09,0x38,        //     Usage (Wheel)
    0x15,0x81,        //     Logical Minimum (-127)
    0x25,0x7F,        //     Logical Maximum (127)
    0x75,0x08,        //     Report Size (8)
    0x95,0x03,        //     Report Count (3)
    0x81,0x06,        //     Input (Data,Var,Rel)
    0xC0,             //   End Collection
    0xC0,             // End Collection

    // --- Keyboard (Report ID 2) ---
    0x05,0x01,        // Usage Page (Generic Desktop)
    0x09,0x06,        // Usage (Keyboard)
    0xA1,0x01,        // Collection (Application)
    0x85,0x02,        //   Report ID (2)
    0x05,0x07,        //   Usage Page (Key Codes)
    0x19,0xE0,        //   Usage Minimum (224 - Left Ctrl)
    0x29,0xE7,        //   Usage Maximum (231 - Right GUI)
    0x15,0x00,        //   Logical Minimum (0)
    0x25,0x01,        //   Logical Maximum (1)
    0x75,0x01,        //   Report Size (1)
    0x95,0x08,        //   Report Count (8)
    0x81,0x02,        //   Input (Data,Var,Abs) - Modifier byte
    0x95,0x01,        //   Report Count (1)
    0x75,0x08,        //   Report Size (8)
    0x81,0x01,        //   Input (Const) - Reserved byte
    0x95,0x05,        //   Report Count (5)
    0x75,0x01,        //   Report Size (1)
    0x05,0x08,        //   Usage Page (LEDs)
    0x19,0x01,        //   Usage Minimum (1)
    0x29,0x05,        //   Usage Maximum (5)
    0x91,0x02,        //   Output (Data,Var,Abs) - LED report
    0x95,0x01,        //   Report Count (1)
    0x75,0x03,        //   Report Size (3)
    0x91,0x01,        //   Output (Const) - LED padding
    0x95,0x06,        //   Report Count (6)
    0x75,0x08,        //   Report Size (8)
    0x15,0x00,        //   Logical Minimum (0)
    0x25,0x65,        //   Logical Maximum (101)
    0x05,0x07,        //   Usage Page (Key Codes)
    0x19,0x00,        //   Usage Minimum (0)
    0x29,0x65,        //   Usage Maximum (101)
    0x81,0x00,        //   Input (Data,Array) - 6 Key codes
    0xC0              // End Collection
};

bool startHid() {
    if (!NimBLEDevice::init(deviceName)) return false;
    NimBLEDevice::setSecurityIOCap(BLE_HS_IO_NO_INPUT_OUTPUT);
    NimBLEDevice::setSecurityAuth(true,false,true);
    NimBLEDevice::setSecurityInitKey(BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID);
    NimBLEDevice::setSecurityRespKey(BLE_SM_PAIR_KEY_DIST_ENC | BLE_SM_PAIR_KEY_DIST_ID);
    auto* server=NimBLEDevice::createServer();
    if (!server) return false;
    server->setCallbacks(&serverEvents,false);
    server->advertiseOnDisconnect(true);
    static NimBLEHIDDevice hid(server);
    hid.setManufacturer("CS Fusion");
    // Keep PnP version 0x0200 identical to v2.0 so existing paired iPhones upgrade seamlessly without unpairing
    hid.setPnp(2,USB_VID,USB_PID,0x0200);
    hid.setHidInfo(0,2);
    hid.setReportMap(comboReportMap,sizeof comboReportMap);
    mouseInput=hid.getInputReport(1);
    kbInput=hid.getInputReport(2);
    kbOutput=hid.getOutputReport(2);
    modeChar=hid.getProtocolMode();
    auto* control=hid.getHidControl();
    if (!mouseInput || !kbInput || !kbOutput || !modeChar || !control) return false;
    modeChar->setCallbacks(&controlEvents);
    control->setCallbacks(&controlEvents);
    mouseInput->setCallbacks(&mouseInputEvents);
    kbInput->setCallbacks(&kbInputEvents);
    uint8_t emptyMouse[4]={};
    uint8_t emptyKb[8]={};
    mouseInput->setValue(emptyMouse,sizeof emptyMouse);
    kbInput->setValue(emptyKb,sizeof emptyKb);
    hid.setBatteryLevel(100);
    adv=NimBLEDevice::getAdvertising();
    if (!adv) return false;
    // Enable Scan Response so names up to 24 chars never overflow the 31-byte legacy adv packet
    adv->enableScanResponse(true);
    // 0x03C0 = Generic HID (composite mouse + keyboard)
    if (!adv->addServiceUUID(hid.getHidService()->getUUID()) ||
        !adv->setAppearance(0x03C0) || !adv->setName(deviceName)) return false;
    adv->setMinInterval(32);
    adv->setMaxInterval(48);
    return server->start();
}

uint32_t pulseStart=0;
bool pulseActive=false;
int shown=-1;
void refreshLight() {
    if (pulseActive && uint32_t(millis()-pulseStart)>=130) pulseActive=false;
    int color=pulseActive ? 3 : (connected(linkState.load()) ? 2 : int(millis()%1800<680));
    if (shown==color) return;
    shown=color;
    rgbLedWrite(led,color==3?30:0,color==2?22:0,color==3?34:color==1?20:0);
}
void pulse() { pulseStart=millis(); pulseActive=true; refreshLight(); }

struct Bluetooth {
    uint32_t session;
    bool report(int buttons,int dx,int dy,int wheel=0) {
        if (!mouseReady(session) || linkState.load()!=session || abs(dx)>127 || abs(dy)>127 || abs(wheel)>8) return false;
        uint8_t msg[]={uint8_t(buttons),uint8_t(dx),uint8_t(dy),uint8_t(wheel)};
        if (!mouseInput->notify(msg,sizeof msg,uint16_t(session))) return false;
        ++numReports;
        return true;
    }
    bool keyReport(uint8_t mod, uint8_t keycode) {
        if (!kbReady(session) || linkState.load()!=session) return false;
        uint8_t msg[8]={mod, 0, keycode, 0, 0, 0, 0, 0};
        if (!kbInput->notify(msg,sizeof msg,uint16_t(session))) return false;
        ++numReports;
        return true;
    }
    bool pressKey(uint8_t mod, uint8_t keycode) {
        if (!keyReport(mod, keycode)) return false;
        waitMs(35 + int(esp_random() % 28));
        if (!keyReport(0, 0)) return false;
        waitMs(30 + int(esp_random() % 25));
        return true;
    }
    void waitMs(int ms) {
        refreshLight();
        delay(ms);
    }
};

// 将可打印 ASCII 字符转为 (modifier, USB HID keycode)
bool asciiToHid(char ch, uint8_t& mod, uint8_t& code) {
    mod = 0; code = 0;
    if (ch >= 'a' && ch <= 'z') { code = uint8_t(4 + (ch - 'a')); return true; }
    if (ch >= 'A' && ch <= 'Z') { mod = 2; code = uint8_t(4 + (ch - 'A')); return true; }
    if (ch >= '1' && ch <= '9') { code = uint8_t(30 + (ch - '1')); return true; }
    if (ch == '0') { code = 39; return true; }
    switch (ch) {
        case ' ': code = 44; return true;
        case '-': code = 45; return true;
        case '_': mod = 2; code = 45; return true;
        case '=': code = 46; return true;
        case '+': mod = 2; code = 46; return true;
        case '.': code = 55; return true;
        case ',': code = 54; return true;
        case '/': code = 56; return true;
        case '?': mod = 2; code = 56; return true;
        case '!': mod = 2; code = 30; return true;
        case '@': mod = 2; code = 31; return true;
        case '#': mod = 2; code = 32; return true;
        case ':': mod = 2; code = 51; return true;
        case ';': code = 51; return true;
        case '\'': code = 52; return true;
        case '"': mod = 2; code = 52; return true;
        default: return false;
    }
}

uint32_t relayCount=0, armedAt=0, armedSession=0;
int armedToken=0;

void relay(int token,int direction,bool fromBoot) {
    pulse();
    if (fromBoot) {
        broadcastPrintf("EVENT MIRROR %d %d BOOT %lu\n",token,direction==1?-180:180,(unsigned long)++relayCount);
    } else {
        replyPort().printf("OK MIRROR %d %d SERIAL %lu\n",token,direction==1?-180:180,(unsigned long)++relayCount);
    }
}
void expireArm() {
    if (armedToken && (uint32_t(millis()-armedAt)>=45000 || linkState.load()!=armedSession)) {
        armedToken=0;
        broadcastPrintln("EVENT DISARM");
    }
}

enum Op {
    WHEEL,MBTN,MIRROR,DISARM,PING,STATUS,CAL,LED,HOME,MOVE,GOTO,TAP,
    SWIPE_UP,SWIPE_DOWN,SWIPE_LEFT,SWIPE_RIGHT,SWIPE,DRAG,NDRAG,CLICK,DOUBLE_CLICK,KEY
};
struct Command { const char* name; Op op; int count; };
constexpr Command commands[]={
    {"WHEEL",WHEEL,1},{"BUTTON",MBTN,1},{"MIRROR",MIRROR,2},{"DISARM",DISARM,0},
    {"PING",PING,0},{"STATUS",STATUS,0},{"CAL",CAL,5},{"LED",LED,1},
    {"HOME",HOME,0},{"MOVE",MOVE,2},{"GOTO",GOTO,2},{"TAP",TAP,2},
    {"SWIPE_UP",SWIPE_UP,0},{"SWIPE_DOWN",SWIPE_DOWN,0},{"SWIPE",SWIPE,5},
    {"DRAG",DRAG,5},{"NDRAG",NDRAG,6},
    {"SWIPE_LEFT",SWIPE_LEFT,0},{"SWIPE_RIGHT",SWIPE_RIGHT,0},
    {"CLICK",CLICK,0},{"DOUBLE_CLICK",DOUBLE_CLICK,0},
    {"KEY",KEY,2}
};

void status() {
    auto s=linkState.load();
    replyPort().printf("OK STATUS name=%s fw=2 fw_ver=2.1.0 connected=%d ready=%d encrypted=%d subscribed=%d kb_sub=%d advertising=%d hid=%d "
                  "cal=%d,%d,%d,%d,%d led=%d flash=%u psram=%u uptime_ms=%lu reports=%lu actions=%lu boot=%lu reason=%d "
                  "epoch=%lu suspended=%d mode=%d controls=%lu interval_1250us=%d latency=%d tx=%lu txerr=%lu relay=%lu armed=%d drag_v=2 anchored=%lu\n",
                  deviceName,connected(s),mouseReady(s),bool(s&ENC),bool(s&SUB_MOUSE),bool(s&SUB_KB),
                  adv && adv->isAdvertising(),hidConfigured,
                  cal.w,cal.h,cal.sx,cal.sy,cal.step,led,unsigned(ESP.getFlashChipSize()),unsigned(ESP.getPsramSize()),
                  millis(),(unsigned long)numReports,(unsigned long)successful,(unsigned long)bootActions,disconnectReason.load(),
                  (unsigned long)(s/GENERATION),suspendState.load(),protocolMode.load(),(unsigned long)controlWrites.load(),
                  intervalUnits.load(),latency.load(),(unsigned long)localTx.load(),(unsigned long)localErrors.load(),
                  (unsigned long)relayCount,armedToken!=0,
                  (unsigned long)(anchor.live(s,successful,millis()) ? successful : 0));
}

const char* perform(Op op,const int* a,uint32_t session) {
    const bool positioned=anchor.take(session,successful,millis());
    if (op==KEY) {
        if (a[0]<0 || a[0]>255 || a[1]<0 || a[1]>101) return "RANGE";
        if (!connected(session)) return "NOT_CONNECTED";
        if (!kbReady(session) || session!=linkState.load()) return "KB_NOT_READY";
        Bluetooth io{session};
        pulse();
        if (!io.pressKey(uint8_t(a[0]), uint8_t(a[1])) || linkState.load()!=session) return "HID_INTERRUPTED";
        ++successful;
        return nullptr;
    }
    if (op==DRAG || op==NDRAG) {
        const int epIdx = (op==NDRAG) ? 4 : 3;
        const int acIdx = (op==NDRAG) ? 5 : 4;
        const int curve = (op==NDRAG) ? a[3] : 0;
        if ((!a[0] && !a[1]) || abs(a[0])>1600 || abs(a[1])>1600 ||
            a[2]<180 || a[2]>5000 || abs(curve)>25 || a[epIdx]<=0 || a[acIdx]<=0) return "RANGE";
        if (!positioned || uint32_t(a[epIdx])!=session/GENERATION || uint32_t(a[acIdx])!=successful)
            return "STALE_POSITION";
        if (suspendState.load()==1 || localErrors.load() || armedToken || digitalRead(BUTTON)==LOW)
            return "NOT_READY";
    }
    if (op==WHEEL && (a[0]==0 || abs(a[0])>8)) return "RANGE";
    if (op==MBTN && (a[0]<1 || a[0]>3)) return "RANGE";
    if (op==MOVE && (abs(a[0])>1600 || abs(a[1])>1600 ||
                    abs(a[0])>cal.step*400 || abs(a[1])>cal.step*400)) return "RANGE";
    if ((op==TAP || op==GOTO || op==SWIPE) && !cal.contains(a[0],a[1])) return "RANGE";
    if (op==SWIPE && (!cal.contains(a[2],a[3]) || a[4]<180 || a[4]>5000 ||
            (cal.x(a[0])==cal.x(a[2]) && cal.y(a[1])==cal.y(a[3])))) return "RANGE";
    if (!connected(session)) return "NOT_CONNECTED";
    if (!mouseReady(session) || session!=linkState.load()) return "NOT_READY";
    if (protocolMode.load()==0) return "BOOT_PROTOCOL";

    Bluetooth io{session};
    MotionV2<Bluetooth> m(io,cal);
    bool ok=false;
    pulse();
    switch (op) {
        case WHEEL: ok=io.report(0,0,0,a[0]); io.waitMs(35); break;
        case MBTN: ok=m.click(false,1<<(a[0]-1)); break;
        case HOME: ok=m.home(); break;
        case MOVE: ok=m.move(a[0],a[1]); break;
        case GOTO: ok=m.point(a[0],a[1]); break;
        case TAP: ok=m.tap(a[0],a[1]); break;
        case SWIPE_UP: case SWIPE_DOWN: ok=m.vertical(op==SWIPE_UP, 0); break;
        case SWIPE_LEFT: case SWIPE_RIGHT: {
            const int left=cal.w/4,right=cal.w*3/4,y=cal.h*58/100;
            ok=m.swipe(op==SWIPE_LEFT?right:left,y,op==SWIPE_LEFT?left:right,y,320,0);
            break;
        }
        case SWIPE: ok=m.swipe(a[0],a[1],a[2],a[3],a[4],0); break;
        case DRAG: ok=m.drag(a[0],a[1],a[2],0); break;
        case NDRAG: ok=m.drag(a[0],a[1],a[2],a[3]); break;
        case CLICK: case DOUBLE_CLICK: ok=m.click(op==DOUBLE_CLICK); break;
        default: return "UNKNOWN";
    }
    if (!ok || linkState.load()!=session) return "HID_INTERRUPTED";
    ++successful;
    if (op==GOTO || (op==MOVE && (a[0] || a[1])))
        anchor.remember(session,successful,millis());
    return nullptr;
}

void executeType(const char* text) {
    anchor.clear();
    uint32_t session = linkState.load();
    if (!connected(session)) { replyPort().println("ERR NOT_CONNECTED"); return; }
    if (!kbReady(session)) { replyPort().println("ERR KB_NOT_READY"); return; }
    Bluetooth io{session};
    pulse();
    for (const char* p = text; *p; ++p) {
        uint8_t mod=0, code=0;
        if (!asciiToHid(*p, mod, code)) continue;
        if (!io.pressKey(mod, code) || linkState.load()!=session) {
            replyPort().println("ERR HID_INTERRUPTED");
            return;
        }
        io.waitMs(25 + int(esp_random() % 55));
    }
    ++successful;
    replyPort().println("OK TYPE");
}

void executeName(char* ctx) {
    anchor.clear();
    char* nextName=strtok_r(nullptr," \t",&ctx);
    if (!nextName) {
        replyPort().printf("OK NAME %s\n", deviceName);
        return;
    }
    if (strtok_r(nullptr," \t",&ctx)) { replyPort().println("ERR ARGS"); return; }
    if (!validBleName(nextName)) { replyPort().println("ERR NAME"); return; }
    if (!haveStore || !settings.putString("ble_name", nextName)) { replyPort().println("ERR STORE"); return; }
    replyPort().printf("OK NAME %s REBOOT_TO_APPLY\n", nextName);
}

void execute(char* line) {
    // 特殊处理 TYPE <任意 ASCII 文本>，允许包含空格
    if (!strncasecmp(line, "TYPE ", 5) && line[5]) {
        executeType(line + 5);
        return;
    }
    char* ctx=nullptr;
    char* word=strtok_r(line," \t",&ctx);
    if (!word) return;
    if (!strcasecmp(word, "NAME")) {
        executeName(ctx);
        return;
    }
    const Command* cmd=nullptr;
    for (const auto& c:commands) if (!strcasecmp(c.name,word)) { cmd=&c; break; }
    if (!cmd) { anchor.clear(); replyPort().println("ERR UNKNOWN"); return; }
    if (cmd->op!=STATUS && cmd->op!=DRAG && cmd->op!=NDRAG) anchor.clear();
    int a[6]={};
    for (int i=0; i<cmd->count; ++i) {
        char* part=strtok_r(nullptr," \t",&ctx);
        if (!part) { anchor.clear(); replyPort().println("ERR ARGS"); return; }
        errno=0;
        char* end=nullptr;
        long n=strtol(part,&end,10);
        const bool counter=(cmd->op==DRAG && i>=3) || (cmd->op==NDRAG && i>=4);
        if (errno || *end || end==part ||
            (counter ? (n<0 || n>2147483647L) : (n < -10000 || n > 10000))) {
            anchor.clear(); replyPort().println("ERR NUMBER"); return;
        }
        a[i]=int(n);
    }
    if (strtok_r(nullptr," \t",&ctx)) { anchor.clear(); replyPort().println("ERR ARGS"); return; }
    if (armedToken && cmd->op!=DISARM && cmd->op!=STATUS && cmd->op!=PING) {
        anchor.clear(); replyPort().println("ERR ARMED"); return;
    }
    switch (cmd->op) {
        case DISARM: armedToken=0; break;
        case MIRROR:
            if (a[0]<1 || a[0]>9999 || abs(a[1])>1) { replyPort().println("ERR RANGE"); return; }
            armedSession=linkState.load();
            if (!mouseReady(armedSession)) { replyPort().println("ERR NOT_READY"); return; }
            if (!a[1]) {
                armedToken=a[0]; armedAt=millis();
                replyPort().printf("OK MIRROR %d ARMED\n",armedToken);
            } else relay(a[0],a[1],false);
            return;
        case PING: pulse(); replyPort().println("OK PONG"); return;
        case STATUS: status(); return;
        case CAL: {
            Calibration next{a[0],a[1],a[2],a[3],a[4]};
            if (!next.valid()) { replyPort().println("ERR RANGE"); return; }
            if (!haveStore || settings.putBytes("cal1",&next,sizeof next)!=sizeof next) {
                replyPort().println("ERR STORE"); return;
            }
            cal=next; break;
        }
        case LED:
            if (a[0]!=38 && a[0]!=48) { replyPort().println("ERR RANGE"); return; }
            if (!haveStore || !settings.putUChar("led",a[0])) { replyPort().println("ERR STORE"); return; }
            rgbLedWrite(led,0,0,0); led=a[0]; shown=-1; pulse(); break;
        default:
            if (const char* err=perform(cmd->op,a,linkState.load())) {
                replyPort().printf("ERR %s\n",err); return;
            }
    }
    replyPort().printf("OK %s\n",cmd->name);
}

struct SerialLineBuf {
    char line[192];
    size_t used=0;
    bool invalid=false;
};
void readOnePort(Stream& port, SerialLineBuf& s) {
    while (port.available()>0) {
        int b=port.read();
        if (b=='\n' || b=='\r') {
            activePort=&port;
            if (s.invalid) { anchor.clear(); replyPort().println("ERR LINE"); }
            else if (s.used) { s.line[s.used]=0; execute(s.line); }
            s.used=0; s.invalid=false;
            break;
        }
        if (s.used==sizeof(s.line)-1 || (b<32 && b!='\t') || b>126) s.invalid=true;
        if (!s.invalid) s.line[s.used++]=char(b);
    }
}
void readSerial() {
    static SerialLineBuf usbBuf, uartBuf;
    readOnePort(Serial, usbBuf);
    readOnePort(Serial0, uartBuf);
}

void pollButton() {
    static bool previous=false, held=false, armed=false;
    static int pressedToken=0;
    static uint32_t changed=0, pressed=0, session=0;
    bool down=digitalRead(BUTTON)==LOW;
    uint32_t now=millis();
    if (down!=previous) { previous=down; changed=now; anchor.clear(); }
    if (now-changed<30) return;
    if (!armed) { if (!down) armed=true; return; }
    if (down==held) return;
    held=down;
    if (down) { pressed=now; session=linkState.load(); pressedToken=armedToken; return; }
    if (now-pressed>650) return;
    if (pressedToken || armedToken) {
        if (armedToken && pressedToken==armedToken && session==armedSession && linkState.load()==session) {
            armedToken=0;
            relay(pressedToken,1,true);
        }
        return;
    }
    int args[6]={};
    const char* err=perform(SWIPE_UP,args,session);
    if (!err) ++bootActions;
    broadcastPrintf("EVENT BOOT SWIPE_UP %s\n",err?err:"OK");
}
} // namespace

void setup() {
    Serial.begin(115200);
    Serial0.begin(115200);
    pinMode(BUTTON,INPUT_PULLUP);
    haveStore=settings.begin("ble-agent",false);
    if (haveStore) {
        Calibration saved;
        if (settings.getBytesLength("cal1")==sizeof saved &&
            settings.getBytes("cal1",&saved,sizeof saved)==sizeof saved && saved.valid()) cal=saved;
        uint8_t pin=settings.getUChar("led",48);
        if (pin==38 || pin==48) led=pin;
        String savedName=settings.getString("ble_name", DEFAULT_NAME);
        if (validBleName(savedName.c_str())) {
            strncpy(deviceName, savedName.c_str(), sizeof(deviceName)-1);
            deviceName[sizeof(deviceName)-1]=0;
        }
    }
    refreshLight();
    hidConfigured=startHid();
    if (hidConfigured) adv->start();
    broadcastPrintf("EVENT START %s fw=2 fw_ver=2.1.0 hid=%d store=%d\n",deviceName,hidConfigured,haveStore);
}

void loop() {
    static uint32_t retry=0;
    if (hidConfigured && !connected(linkState.load()) && millis()-retry>2500) {
        retry=millis();
        if (!adv->isAdvertising()) adv->start();
    }
    refreshLight();
    expireArm();
    if (!anchor.live(linkState.load(),successful,millis()) ||
        suspendState.load()==1 || protocolMode.load()==0) anchor.clear();
    pollButton();
    readSerial();
    delay(2);
}
