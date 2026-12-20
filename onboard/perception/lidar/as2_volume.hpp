#pragma once
#include <array>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <vector>
#include <stdexcept>

namespace as2 {
// Positions in the level base frame at acquisition. Payload is little endian.
// Each primitive is the 3x4 forward transform followed by half extents.
// A sphere has only x, a cylinder has radius x and half length z.
struct Part {
  float t[3][4], x, y, z;
  float extent() const { return std::sqrt(x * x + y * y + z * z); }
  bool overlaps(float a, float b, float c, float r) const {
    a -= t[0][3];
    b -= t[1][3];
    c -= t[2][3];
    auto axis = [&](int i) { return a * t[0][i] + b * t[1][i] + c * t[2][i]; };
    if (z == 0)
      return a * a + b * b + c * c <= (x + r) * (x + r);
    float w = std::max(0.f, std::abs(axis(2)) - z);
    if (w > r)
      return false;
    float u = axis(0), v = axis(1);
    if (y == 0) {
      float d = x + std::sqrt(std::max(0.f, r * r - w * w));
      return u * u + v * v <= d * d;
    }
    u = std::max(0.f, std::abs(u) - x);
    v = std::max(0.f, std::abs(v) - y);
    return u * u + v * v + w * w <= r * r;
  }
};
struct Point {
  float x, y, z;
};
static_assert(sizeof(Part) == 60 && sizeof(Point) == 12);

class Volume {
  // Enclose the whole rotated JT128 cube. Never shrink it to a point.
  static constexpr float radius = .04330128f;
  std::array<Part, 31> parts;
  float reach = 0;
  static constexpr int N = 32;
  std::array<std::vector<Point>, N * N> cells;
  static int bin(float a) { return std::clamp(std::floor(a * 4 + N / 2), 0.f, float(N - 1)); }
  static constexpr int B = 32;
  std::array<uint32_t, B * B * B> nearby{};
  static int local(float x) { return std::clamp(std::floor(x * 20 + B / 2), 0.f, float(B - 1)); }

public:
  float tx = 0, ty = 0, cosine = 1, sine = 0;
  Volume(const uint8_t *data, size_t size) {
    if (size < sizeof(parts) || (size - sizeof(parts)) % sizeof(Point) ||
        size > sizeof(parts) + 128 * 128 * 24 * sizeof(Point))
      throw std::invalid_argument("AS2 frame size");
    std::memcpy(parts.data(), data, sizeof(parts));
    for (size_t i = 0; i < parts.size(); ++i) {
      const auto &p = parts[i];
      if (!(p.x > 0 && p.y >= 0 && p.z >= 0 && (p.z > 0 || p.y == 0) && std::isfinite(p.extent())))
        throw std::invalid_argument("AS2 primitive");
      for (const auto &row : p.t)
        for (float a : row)
          if (!std::isfinite(a))
            throw std::invalid_argument("AS2 pose");
      float d = p.extent() + radius;
      float x = p.t[0][3], y = p.t[1][3], z = p.t[2][3];
      reach = std::max(reach, std::hypot(x, y) + d);
      for (int k = local(z - d); k <= local(z + d); k++)
        for (int j = local(y - d); j <= local(y + d); j++)
          for (int h = local(x - d); h <= local(x + d); h++)
            nearby[(k * B + j) * B + h] |= 1u << i;
    }
    for (size_t off = sizeof(parts); off < size; off += sizeof(Point)) {
      Point p;
      std::memcpy(&p, data + off, sizeof(p));
      if (!(std::isfinite(p.x) && std::isfinite(p.y) && std::isfinite(p.z)))
        throw std::invalid_argument("AS2 voxel");
      cells[bin(p.y) * N + bin(p.x)].push_back(p);
    }
  }
  bool hit(float wx, float wy, float yaw) const {
    if (!std::isfinite(wx) || !std::isfinite(wy) || !std::isfinite(yaw))
      return true;
    float x = cosine * (wx - tx) + sine * (wy - ty), y = cosine * (wy - ty) - sine * (wx - tx);
    float ca = std::cos(yaw), sa = std::sin(yaw);
    float c = ca * cosine + sa * sine, s = sa * cosine - ca * sine;
    for (int j = bin(y - reach); j <= bin(y + reach); ++j)
      for (int i = bin(x - reach); i <= bin(x + reach); ++i)
        for (auto p : cells[j * N + i]) {
          float dx = p.x - x, dy = p.y - y;
          if (dx * dx + dy * dy > reach * reach)
            continue;
          float a = dx * c + dy * s, b = dy * c - dx * s;
          auto mask = nearby[(local(p.z) * B + local(b)) * B + local(a)];
          while (mask) {
            if (parts[__builtin_ctz(mask)].overlaps(a, b, p.z, radius))
              return true;
            mask &= mask - 1;
          }
        }
    return false;
  }
};
} // namespace as2
