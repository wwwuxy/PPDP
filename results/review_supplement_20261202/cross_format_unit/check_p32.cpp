// Local standard-derived integer cross-check, adapted from tools/validate_p32_fma_reference.cpp.
// No linked SoftPosit library, host float, or hardware-generated golden.
#include <boost/multiprecision/cpp_int.hpp>
#include <array>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <stdexcept>
using namespace std;
namespace {
using UInt = boost::multiprecision::uint512_t;
constexpr uint32_t kNaR = UINT32_C(0x80000000);
constexpr uint32_t kMaxPos = UINT32_C(0x7fffffff);
constexpr int kUnitExponent = -240;

struct Decoded {
  uint64_t significand;
  int exponent;
};

// Decode a positive raw 32- or 33-bit encoding as significand * 2^exponent.
// Missing exponent bits are zero, including the unterminated maxpos regime.
Decoded decode_positive(uint64_t raw, int width) {
  if (raw == 0) return {0, 0};
  int bit = width - 2;
  const bool regime_bit = (raw >> bit) & 1;
  int run = 0;
  while (bit >= 0 && bool((raw >> bit) & 1) == regime_bit) {
    ++run;
    --bit;
  }
  const int regime = regime_bit ? run - 1 : -run;
  --bit;  // Skip the regime terminator, if present.
  int exponent = 0;
  for (int index = 0; index < 2; ++index, --bit) {
    exponent = 2 * exponent + (bit >= 0 ? ((raw >> bit) & 1) : 0);
  }
  const int fraction_bits = bit < 0 ? 0 : bit + 1;
  const uint64_t implicit = UINT64_C(1) << fraction_bits;
  return {implicit | (raw & (implicit - 1)),
          4 * regime + exponent - fraction_bits};
}

UInt units(Decoded value) {
  return UInt(value.significand) << (value.exponent - kUnitExponent);
}

uint32_t magnitude(uint32_t raw) { return raw >> 31 ? uint32_t(0) - raw : raw; }

uint32_t round_positive(const UInt& exact) {
  if (exact == 0) return 0;
  if (exact <= units(decode_positive(1, 32))) return 1;
  if (exact >= units(decode_positive(kMaxPos, 32))) return kMaxPos;
  uint32_t lower = 1, upper = kMaxPos;
  while (upper - lower > 1) {
    const uint32_t middle = lower + (upper - lower) / 2;
    if (units(decode_positive(middle, 32)) <= exact) lower = middle;
    else upper = middle;
  }
  if (exact == units(decode_positive(lower, 32))) return lower;
  // The standard uses the virtual (n+1)-bit U1 encoding, which differs from
  // the absolute midpoint where the 32-bit format omits exponent bits.
  const UInt threshold = units(decode_positive((uint64_t(lower) << 1) | 1, 33));
  return exact < threshold || (exact == threshold && (lower & 1) == 0)
             ? lower : upper;
}

uint32_t exact_fma(uint32_t a, uint32_t b, uint32_t c) {
  if (a == kNaR || b == kNaR || c == kNaR) return kNaR;
  const Decoded da = decode_positive(magnitude(a), 32);
  const Decoded db = decode_positive(magnitude(b), 32);
  const Decoded dc = decode_positive(magnitude(c), 32);
  // The largest magnitude is 2^240 + 2^120, below 2^481 in these units.
  UInt product = UInt(da.significand) * db.significand;
  product <<= da.exponent + db.exponent - kUnitExponent;
  const UInt accumulator = units(dc);
  bool negative = ((a ^ b) >> 31) != 0;
  UInt result;
  if (negative == bool(c >> 31)) result = product + accumulator;
  else if (product >= accumulator) result = product - accumulator;
  else {
    result = accumulator - product;
    negative = (c >> 31) != 0;
  }
  const uint32_t rounded = round_positive(result);
  return negative ? uint32_t(0) - rounded : rounded;
}

void check_independent_anchors() {
  const std::array<std::array<uint32_t, 4>, 6> cases{{
      {{0x2c000000, 0xe8700000, 0xf964c614, 0xf1104c61}},
      {{0xefe80000, 0x19f80000, 0xf1104c61, 0xf0f7dd21}},
      {{0x49a13fd1, 0x4d7ab15b, 0xa7e323e1, 0x003b304b}},
      {{0x40000000, 0xc0000000, 0x40000000, 0x00000000}},
      {{0x00000001, 0x00000001, 0x00000000, 0x00000001}},
      {{0x80000000, 0x00000000, 0x00000000, 0x80000000}},
  }};
  for (const auto& test : cases) {
    if (exact_fma(test[0], test[1], test[2]) != test[3])
      throw std::runtime_error("independent integer-oracle anchor failed");
  }
  // At the exponent-truncation boundary, these are virtual-encoding ties.
  if (round_positive(UInt(1) << 122) != 2 ||
      round_positive(UInt(1) << 358) != 0x7ffffffe)
    throw std::runtime_error("standard section 4.1 threshold anchor failed");
}

uint32_t word(const unsigned char* p) {
 return uint32_t(p[0])|uint32_t(p[1])<<8|uint32_t(p[2])<<16|uint32_t(p[3])<<24;
}
uint32_t from_fp32(uint32_t raw) {
 const int e=(raw>>23)&255; if(e==255) throw runtime_error("special FP32 input");
 const uint64_t m=(raw&0x7fffff)|(e?0x800000:0);
 UInt exact=UInt(m)<<( (e?e-150:-149) - kUnitExponent );
 const uint32_t rounded=round_positive(exact);
 return raw>>31 ? uint32_t(0)-rounded:rounded;
}
}
int main(int argc,char** argv) {
 try {
  check_independent_anchors(); uint64_t checked=0,conversion=0;
  for(int file=1;file<argc;++file) {
   ifstream input(argv[file],ios::binary); if(!input)throw runtime_error("cannot open dataset");
   array<unsigned char,112> bytes;
   while(input.read(reinterpret_cast<char*>(bytes.data()),bytes.size())) {
    auto w=[&](size_t i){return word(bytes.data()+4*i);};
    const auto id=w(0),op=w(1),active=w(3);
    for(size_t l=0;l<active;++l) {
     const uint32_t a=from_fp32(w(4+l)),b=from_fp32(w(8+l));
     if(a!=w(12+l)||b!=w(16+l))throw runtime_error(string("P32 conversion mismatch file=")+argv[file]+" row="+to_string(id));
     const uint32_t expected=op==1?exact_fma(a,0x40000000,b):exact_fma(a,b,0);
     if(expected!=w(24+l))throw runtime_error(string("P32 arithmetic mismatch file=")+argv[file]+" row="+to_string(id));
     conversion+=2; ++checked;
    }
   }
   if(input.gcount())throw runtime_error("partial record");
  }
  cout<<"uint512 standard-U1 cross-check: "<<conversion<<" input encodings, "<<checked<<" arithmetic goldens, 0 disagreements; literal FMA/U1 anchors pass\n";
  return 0;
 }catch(const exception& e){cerr<<e.what()<<'\n';return 1;}
}
