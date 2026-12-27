#pragma once
#include <stdint.h>
#include <stdlib.h>
#include <math.h>
#include <esp_system.h>

// 逻辑坐标与 HID 位移分开。沿用原机校准结构，100% 向下兼容。
struct Calibration {
    int w=390, h=844, sx=24, sy=25, step=6;
    int x(int px) const { return (px*sx + 50)/100; }
    int y(int py) const { return (py*sy + 50)/100; }
    bool contains(int a, int b) const { return a>=0 && a<w && b>=0 && b<h; }
    bool valid() const {
        return w>=120 && w<=4096 && h>=200 && h<=4096 &&
               sx>=5 && sx<=300 && sy>=5 && sy<=300 && step>=2 && step<=32 &&
               x(w-1)<=1600 && y(h-1)<=1600 &&
               x(w-1)<=step*400 && y(h-1)<=step*400;
    }
};

struct DragAnchor {
    static constexpr uint32_t TTL=3500;
    uint32_t session=0, actions=0, at=0;
    bool valid=false;
    void clear() { valid=false; }
    void remember(uint32_t s, uint32_t seq, uint32_t now) {
        session=s; actions=seq; at=now; valid=true;
    }
    bool live(uint32_t s,uint32_t seq,uint32_t now) const {
        return valid && s==session && seq==actions && uint32_t(now-at)<TTL;
    }
    bool take(uint32_t s,uint32_t seq,uint32_t now) {
        const bool allowed=live(s,seq,now);
        clear();
        return allowed;
    }
};

template<class IO>
class MotionV2 {
    IO& io;
    Calibration c;

    static int randRange(int lo, int hi) {
        if (hi <= lo) return lo;
        return lo + int(esp_random() % uint32_t(hi - lo + 1));
    }

    // 非对称 Minimum-Jerk 进度函数：起步发力略快，末段柔和减速
    // bias > 0 时峰值略前移（模拟真人手指甩动发力）
    static float naturalProgress(float u, float bias) {
        if (u <= 0.0f) return 0.0f;
        if (u >= 1.0f) return 1.0f;
        // 轻微时间扭曲，使加速段比减速段更干脆
        float t = powf(u, 1.0f - bias);
        float t2 = t * t;
        float t3 = t2 * t;
        // Minimum-Jerk: 10t^3 - 15t^4 + 6t^5
        return t3 * (10.0f + t * (-15.0f + 6.0f * t));
    }

    bool locate(int x, int y) {
        if (!home() || !move(c.x(x), c.y(y))) return false;
        io.waitMs(randRange(52, 78));
        return true;
    }

    bool release() {
        for (int i=0; i<3; ++i) {
            if (io.report(0,0,0)) { io.waitMs(randRange(24, 38)); return true; }
            io.waitMs(18);
        }
        return false;
    }

public:
    MotionV2(IO& io, Calibration c): io(io), c(c) {}

    bool home() {
        for (int i=0; i<24; ++i) {
            if (!io.report(0,-110,-110)) return false;
            io.waitMs(randRange(13, 17));
        }
        io.waitMs(randRange(55, 75));
        return true;
    }

    // 精准定位移动：保持恒定步速不触发 iOS 指针加速度跳档（确保所有点击 100% 准），
    // 同时保留极轻微的平滑微弧，终点累积精确零漂移。
    bool move(int dx, int dy) {
        const int distance = abs(dx) > abs(dy) ? abs(dx) : abs(dy);
        if (distance == 0) return true;
        const int count = (distance + c.step - 1) / c.step;
        const float distF = hypotf(float(dx), float(dy));
        float perpX = -float(dy) / distF;
        float perpY =  float(dx) / distF;
        float arcAmp = 0.0f;
        if (distF >= 30.0f) {
            float sign = (esp_random() & 1) ? 1.0f : -1.0f;
            arcAmp = sign * fminf(2.5f, distF * 0.015f);
        }
        int lastX = 0, lastY = 0;
        for (int i = 1; i <= count; ++i) {
            float u = float(i) / float(count);
            float arch = (i == count) ? 0.0f : (4.0f * u * (1.0f - u) * arcAmp);
            int x = (i == count) ? dx : int(lroundf(float(dx) * u + perpX * arch));
            int y = (i == count) ? dy : int(lroundf(float(dy) * u + perpY * arch));
            if (!io.report(0, x - lastX, y - lastY)) return false;
            lastX = x;
            lastY = y;
            io.waitMs(randRange(14, 19));
        }
        return true;
    }

    bool click(bool twice, int mask=1) {
        for (int i=0; i<(twice ? 2 : 1); ++i) {
            if (i) io.waitMs(randRange(68, 96));
            if (!io.report(mask,0,0)) { release(); return false; }
            io.waitMs(randRange(46, 72));
            if (!release()) return false;
        }
        return true;
    }

    bool point(int x,int y) { return locate(x,y); }
    bool tap(int x,int y) { return locate(x,y) && click(false); }

    bool swipe(int x1,int y1,int x2,int y2,int ms,int curve=0) {
        const int dx=c.x(x2)-c.x(x1), dy=c.y(y2)-c.y(y1);
        if (!(dx || dy) || !locate(x1,y1)) return false;
        return drag(dx,dy,ms,curve);
    }

    // 自然微弧非对称变速拖拽：
    // curve=0 时自动按距离生成自然拇指弧度，也可显式指定 -20..20
    bool drag(int dx, int dy, int ms, int curve=0) {
        if (!(dx || dy) || dx < -1600 || dx > 1600 || dy < -1600 || dy > 1600 ||
            ms < 180 || ms > 5000 || curve < -25 || curve > 25) return false;
        if (!io.report(1, 0, 0)) { release(); return false; }
        io.waitMs(randRange(42, 68));

        const float dist = hypotf(float(dx), float(dy));
        const float perpX = -float(dy) / dist;
        const float perpY =  float(dx) / dist;
        float arcAmp = float(curve);
        if (curve == 0) {
            // 默认自动加一点符合大拇指划动的柔和微弧
            float sign = (esp_random() & 1) ? 1.0f : -1.0f;
            arcAmp = sign * fminf(9.0f, fmaxf(2.0f, dist * 0.045f));
        }

        // 动态步数 (18..28步)，按时长自适应
        int n = ms / 14;
        if (n < 18) n = 18;
        if (n > 28) n = 28;
        const float bias = 0.14f + 0.01f * float(randRange(0, 10));

        int lastX = 0, lastY = 0;
        int spent = 0;
        for (int i = 1; i <= n; ++i) {
            float u = float(i) / float(n);
            float p = (i == n) ? 1.0f : naturalProgress(u, bias);
            float arch = 4.0f * u * (1.0f - u) * arcAmp;
            int tx = (i == n) ? dx : int(lroundf(float(dx) * p + perpX * arch));
            int ty = (i == n) ? dy : int(lroundf(float(dy) * p + perpY * arch));

            int sx = tx - lastX;
            int sy = ty - lastY;
            if (sx > 120) sx = 120; else if (sx < -120) sx = -120;
            if (sy > 120) sy = 120; else if (sy < -120) sy = -120;

            if (!io.report(1, sx, sy)) { release(); return false; }
            lastX += sx;
            lastY += sy;

            int targetTime = (ms * i) / n;
            int dt = targetTime - spent + randRange(-2, 2);
            if (dt < 8) dt = 8;
            if (dt > 60) dt = 60;
            io.waitMs(dt);
            spent += dt;
        }
        io.waitMs(randRange(15, 32));
        return release();
    }

    bool vertical(bool up, int curve=0) {
        const int x = c.w * randRange(40, 56) / 100;
        const int y1 = c.h * (up ? randRange(70, 76) : randRange(22, 28)) / 100;
        const int y2 = c.h * (up ? randRange(16, 22) : randRange(74, 80)) / 100;
        const int ms = randRange(240, 320);
        return swipe(x, y1, x + randRange(-14, 14), y2, ms, curve);
    }
};
