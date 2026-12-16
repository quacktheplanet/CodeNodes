// CodeNodes: the GLSL side of Nodes to Code. Blender's node maths, hashes and noise, so a
// tree's vertex-moving part gives the same positions in a vertex shader (GLSL ES 3.00).
// Sections are pasted into an exported module as they are needed.

// ==== core ====
float cn_div(float a, float b) { return b == 0.0 ? 0.0 : a / b; }
vec3 cn_div3(vec3 a, vec3 b) { return vec3(cn_div(a.x, b.x), cn_div(a.y, b.y), cn_div(a.z, b.z)); }
// C's fmod: the result takes the sign of a (GLSL's mod() takes the sign of b)
float cn_fmod(float a, float b) {
  if (b == 0.0) return 0.0;
  float r = a - b * trunc(a / b);
  if (r != 0.0 && (r < 0.0) != (a < 0.0)) r += (a < 0.0 ? -abs(b) : abs(b));
  return r;
}
vec3 cn_fmod3(vec3 a, vec3 b) { return vec3(cn_fmod(a.x, b.x), cn_fmod(a.y, b.y), cn_fmod(a.z, b.z)); }
float cn_floormod(float a, float b) { return b != 0.0 ? a - floor(a / b) * b : 0.0; }
float cn_pow(float a, float b) {
  if (a < 0.0) {
    if (b != floor(b)) return 0.0;
    float r = pow(-a, b);
    return mod(abs(b), 2.0) >= 1.0 ? -r : r;
  }
  if (a == 0.0) return b == 0.0 ? 1.0 : (b > 0.0 ? 0.0 : 1.0 / 0.0);
  return pow(a, b);
}
vec3 cn_pow3(vec3 a, vec3 b) { return vec3(cn_pow(a.x, b.x), cn_pow(a.y, b.y), cn_pow(a.z, b.z)); }
float cn_log(float a, float b) { return (a <= 0.0 || b <= 0.0) ? 0.0 : cn_div(log(a), log(b)); }
float cn_invsqrt(float a) { return a > 0.0 ? inversesqrt(a) : 0.0; }
float cn_compare(float a, float b, float c) { return (a == b || abs(a - b) <= max(c, 1.1920929e-7)) ? 1.0 : 0.0; }
float cn_smin(float a, float b, float c) {
  if (c != 0.0) {
    float h = max(c - abs(a - b), 0.0) / c;
    return min(a, b) - h * h * h * c * (1.0 / 6.0);
  }
  return min(a, b);
}
float cn_wrap(float a, float mx, float mn) {
  float range = mx - mn;
  return range != 0.0 ? a - (range * floor((a - mn) / range)) : mn;
}
vec3 cn_wrap3(vec3 a, vec3 b, vec3 c) { return vec3(cn_wrap(a.x, b.x, c.x), cn_wrap(a.y, b.y, c.y), cn_wrap(a.z, b.z, c.z)); }
float cn_pingpong(float a, float s) { return s == 0.0 ? 0.0 : abs(fract((a - s) / (s * 2.0)) * s * 2.0 - s); }
vec3 cn_normalize(vec3 v) { float l = dot(v, v); return l > 1.0e-35 ? v * inversesqrt(l) : vec3(0.0); }
vec3 cn_project(vec3 a, vec3 b) { float l = dot(b, b); return l == 0.0 ? vec3(0.0) : b * (dot(a, b) / l); }
float cn_mapLinear(float v, float fmin, float fmax, float tmin, float tmax) {
  return tmin + cn_div(v - fmin, fmax - fmin) * (tmax - tmin);
}
float cn_mapStepped(float v, float fmin, float fmax, float tmin, float tmax, float steps) {
  float f = cn_div(floor(cn_div(v - fmin, fmax - fmin) * (steps + 1.0)), steps);
  return tmin + f * (tmax - tmin);
}
float cn_mapSmooth(float v, float fmin, float fmax, float tmin, float tmax) {
  float t = clamp(cn_div(v - fmin, fmax - fmin), 0.0, 1.0);
  return tmin + ((3.0 - 2.0 * t) * (t * t)) * (tmax - tmin);
}
float cn_mapSmoother(float v, float fmin, float fmax, float tmin, float tmax) {
  float t = clamp(cn_div(v - fmin, fmax - fmin), 0.0, 1.0);
  return tmin + (t * t * t * (t * (t * 6.0 - 15.0) + 10.0)) * (tmax - tmin);
}
float cn_clampRange(float v, float a, float b) { return a > b ? clamp(v, b, a) : clamp(v, a, b); }

// Bob Jenkins' lookup3, as Blender's noise.cc uses it
uint cn_rot(uint x, int k) { return (x << k) | (x >> (32 - k)); }
uint cn_final(uint a, uint b, uint c) {
  c ^= b; c -= cn_rot(b, 14);
  a ^= c; a -= cn_rot(c, 11);
  b ^= a; b -= cn_rot(a, 25);
  c ^= b; c -= cn_rot(b, 16);
  a ^= c; a -= cn_rot(c, 4);
  b ^= a; b -= cn_rot(a, 14);
  c ^= b; c -= cn_rot(b, 24);
  return c;
}
uint cn_hash(uint kx) { uint i = 0xdeadbeefu + 17u; return cn_final(i + kx, i, i); }
uint cn_hash(uint kx, uint ky) { uint i = 0xdeadbeefu + 21u; return cn_final(i + kx, i + ky, i); }
uint cn_hash(uint kx, uint ky, uint kz) { uint i = 0xdeadbeefu + 25u; return cn_final(i + kx, i + ky, i + kz); }
uint cn_hash(uint kx, uint ky, uint kz, uint kw) {
  uint i = 0xdeadbeefu + 29u;
  uint a = i + kx, b = i + ky, c = i + kz;
  a -= c; a ^= cn_rot(c, 4); c += b;
  b -= a; b ^= cn_rot(a, 6); a += c;
  c -= b; c ^= cn_rot(b, 8); b += a;
  a -= c; a ^= cn_rot(c, 16); c += b;
  b -= a; b ^= cn_rot(a, 19); a += c;
  c -= b; c ^= cn_rot(b, 4); b += a;
  return cn_final(a + kw, b, c);
}
float cn_u01(uint k) { return float(k) / 4294967296.0; }
float cn_rand_float(float mn, float mx, int id, int seed) { return cn_u01(cn_hash(uint(seed), uint(id))) * (mx - mn) + mn; }
vec3 cn_rand_vec(vec3 mn, vec3 mx, int id, int seed) {
  vec3 r = vec3(cn_u01(cn_hash(uint(seed), uint(id), 0u)), cn_u01(cn_hash(uint(seed), uint(id), 1u)),
                cn_u01(cn_hash(uint(seed), uint(id), 2u)));
  return r * (mx - mn) + mn;
}
int cn_rand_int(int mn, int mx, int id, int seed) {
  if (mn > mx) { int t = mn; mn = mx; mx = t; }
  uint h = cn_hash(uint(id), uint(seed)), range = uint(mx) - uint(mn) + 1u;
  return int(uint(mn) + (range == 0u ? h : h % range));
}
bool cn_rand_bool(float p, int id, int seed) { return cn_u01(cn_hash(uint(id), uint(seed))) <= p; }

// ==== noise ====
float cn_fade(float t) { return t * t * t * (t * (t * 6.0 - 15.0) + 10.0); }
float cn_grad(uint h, float x) {
  h &= 15u;
  float g = float(1u + (h & 7u));
  return ((h & 8u) != 0u ? -g : g) * x;
}
float cn_grad(uint h, float x, float y) {
  h &= 7u;
  float u = h < 4u ? x : y, v = 2.0 * (h < 4u ? y : x);
  return ((h & 1u) != 0u ? -u : u) + ((h & 2u) != 0u ? -v : v);
}
float cn_grad(uint h, float x, float y, float z) {
  h &= 15u;
  float u = h < 8u ? x : y, vt = (h == 12u || h == 14u) ? x : z, v = h < 4u ? y : vt;
  return ((h & 1u) != 0u ? -u : u) + ((h & 2u) != 0u ? -v : v);
}
float cn_grad(uint h, float x, float y, float z, float w) {
  h &= 31u;
  float u = h < 24u ? x : y, v = h < 16u ? y : z, s = h < 8u ? z : w;
  return ((h & 1u) != 0u ? -u : u) + ((h & 2u) != 0u ? -v : v) + ((h & 4u) != 0u ? -s : s);
}
// Blender repeats the noise every 100000 units
float cn_wp(float p) { return cn_fmod(p, 100000.0) + (abs(p) >= 1000000.0 ? 0.5 : 0.0); }
float cn_perlin(float p) {
  p = cn_wp(p);
  float fl = floor(p), fx = p - fl, u = cn_fade(fx);
  uint X = uint(int(fl));
  return mix(cn_grad(cn_hash(X), fx), cn_grad(cn_hash(X + 1u), fx - 1.0), u) * 0.25;
}
float cn_perlin(vec2 p) {
  p = vec2(cn_wp(p.x), cn_wp(p.y));
  vec2 fl = floor(p), f = p - fl;
  float u = cn_fade(f.x), v = cn_fade(f.y), u1 = 1.0 - u;
  uint X = uint(int(fl.x)), Y = uint(int(fl.y));
  float r = (1.0 - v) * (cn_grad(cn_hash(X, Y), f.x, f.y) * u1 + cn_grad(cn_hash(X + 1u, Y), f.x - 1.0, f.y) * u) +
            v * (cn_grad(cn_hash(X, Y + 1u), f.x, f.y - 1.0) * u1 + cn_grad(cn_hash(X + 1u, Y + 1u), f.x - 1.0, f.y - 1.0) * u);
  return r * 0.6616;
}
float cn_perlin(vec3 p) {
  p = vec3(cn_wp(p.x), cn_wp(p.y), cn_wp(p.z));
  vec3 fl = floor(p), f = p - fl;
  float u = cn_fade(f.x), v = cn_fade(f.y), w = cn_fade(f.z), u1 = 1.0 - u, v1 = 1.0 - v;
  uint X = uint(int(fl.x)), Y = uint(int(fl.y)), Z = uint(int(fl.z));
  float r = (1.0 - w) * (v1 * (cn_grad(cn_hash(X, Y, Z), f.x, f.y, f.z) * u1 + cn_grad(cn_hash(X + 1u, Y, Z), f.x - 1.0, f.y, f.z) * u) +
                         v * (cn_grad(cn_hash(X, Y + 1u, Z), f.x, f.y - 1.0, f.z) * u1 + cn_grad(cn_hash(X + 1u, Y + 1u, Z), f.x - 1.0, f.y - 1.0, f.z) * u)) +
            w * (v1 * (cn_grad(cn_hash(X, Y, Z + 1u), f.x, f.y, f.z - 1.0) * u1 + cn_grad(cn_hash(X + 1u, Y, Z + 1u), f.x - 1.0, f.y, f.z - 1.0) * u) +
                 v * (cn_grad(cn_hash(X, Y + 1u, Z + 1u), f.x, f.y - 1.0, f.z - 1.0) * u1 + cn_grad(cn_hash(X + 1u, Y + 1u, Z + 1u), f.x - 1.0, f.y - 1.0, f.z - 1.0) * u));
  return r * 0.982;
}
float cn_cube4(uint X, uint Y, uint Z, uint W, vec3 f, float fw, float u, float v, float t) {
  float u1 = 1.0 - u, v1 = 1.0 - v;
  return (1.0 - t) * (v1 * (cn_grad(cn_hash(X, Y, Z, W), f.x, f.y, f.z, fw) * u1 + cn_grad(cn_hash(X + 1u, Y, Z, W), f.x - 1.0, f.y, f.z, fw) * u) +
                      v * (cn_grad(cn_hash(X, Y + 1u, Z, W), f.x, f.y - 1.0, f.z, fw) * u1 + cn_grad(cn_hash(X + 1u, Y + 1u, Z, W), f.x - 1.0, f.y - 1.0, f.z, fw) * u)) +
         t * (v1 * (cn_grad(cn_hash(X, Y, Z + 1u, W), f.x, f.y, f.z - 1.0, fw) * u1 + cn_grad(cn_hash(X + 1u, Y, Z + 1u, W), f.x - 1.0, f.y, f.z - 1.0, fw) * u) +
              v * (cn_grad(cn_hash(X, Y + 1u, Z + 1u, W), f.x, f.y - 1.0, f.z - 1.0, fw) * u1 + cn_grad(cn_hash(X + 1u, Y + 1u, Z + 1u, W), f.x - 1.0, f.y - 1.0, f.z - 1.0, fw) * u));
}
float cn_perlin(vec4 p) {
  p = vec4(cn_wp(p.x), cn_wp(p.y), cn_wp(p.z), cn_wp(p.w));
  vec4 fl = floor(p), f = p - fl;
  float u = cn_fade(f.x), v = cn_fade(f.y), t = cn_fade(f.z), s = cn_fade(f.w);
  uint X = uint(int(fl.x)), Y = uint(int(fl.y)), Z = uint(int(fl.z)), W = uint(int(fl.w));
  return mix(cn_cube4(X, Y, Z, W, f.xyz, f.w, u, v, t), cn_cube4(X, Y, Z, W + 1u, f.xyz, f.w - 1.0, u, v, t), s) * 0.8344;
}
// the random offsets that seed each distortion axis
float cn_off(float seed, float k) { return 100.0 + cn_u01(cn_hash(floatBitsToUint(seed), floatBitsToUint(k))) * 100.0; }
float cn_distort(float p, float s) { return p + cn_perlin(p + 100.0 + cn_u01(cn_hash(floatBitsToUint(0.0))) * 100.0) * s; }
vec2 cn_distort(vec2 p, float s) {
  return p + vec2(cn_perlin(p + vec2(cn_off(0.0, 0.0), cn_off(0.0, 1.0))),
                  cn_perlin(p + vec2(cn_off(1.0, 0.0), cn_off(1.0, 1.0)))) * s;
}
vec3 cn_distort(vec3 p, float s) {
  return p + vec3(cn_perlin(p + vec3(cn_off(0.0, 0.0), cn_off(0.0, 1.0), cn_off(0.0, 2.0))),
                  cn_perlin(p + vec3(cn_off(1.0, 0.0), cn_off(1.0, 1.0), cn_off(1.0, 2.0))),
                  cn_perlin(p + vec3(cn_off(2.0, 0.0), cn_off(2.0, 1.0), cn_off(2.0, 2.0)))) * s;
}
vec4 cn_distort(vec4 p, float s) {
  return p + vec4(cn_perlin(p + vec4(cn_off(0.0, 0.0), cn_off(0.0, 1.0), cn_off(0.0, 2.0), cn_off(0.0, 3.0))),
                  cn_perlin(p + vec4(cn_off(1.0, 0.0), cn_off(1.0, 1.0), cn_off(1.0, 2.0), cn_off(1.0, 3.0))),
                  cn_perlin(p + vec4(cn_off(2.0, 0.0), cn_off(2.0, 1.0), cn_off(2.0, 2.0), cn_off(2.0, 3.0))),
                  cn_perlin(p + vec4(cn_off(3.0, 0.0), cn_off(3.0, 1.0), cn_off(3.0, 2.0), cn_off(3.0, 3.0)))) * s;
}
// fBm: the Noise Texture node's default type. One copy for each number of dimensions.
#define CN_FBM(T) \
float cn_noise_fbm(T p, float detail, float roughness, float lacunarity, float distortion, bool normalize) { \
  detail = clamp(detail, 0.0, 15.0); roughness = max(roughness, 0.0); \
  if (distortion != 0.0) p = cn_distort(p, distortion); \
  float fscale = 1.0, amp = 1.0, maxamp = 0.0, sum = 0.0; \
  for (int i = 0; i <= int(detail); i++) { \
    sum += cn_perlin(fscale * p) * amp; maxamp += amp; amp *= roughness; fscale *= lacunarity; \
  } \
  float rmd = detail - floor(detail); \
  if (rmd != 0.0) { \
    float sum2 = sum + cn_perlin(fscale * p) * amp; \
    return normalize ? mix(0.5 * sum / maxamp + 0.5, 0.5 * sum2 / (maxamp + amp) + 0.5, rmd) : mix(sum, sum2, rmd); \
  } \
  return normalize ? 0.5 * sum / maxamp + 0.5 : sum; \
}
CN_FBM(float)
CN_FBM(vec2)
CN_FBM(vec3)
CN_FBM(vec4)
