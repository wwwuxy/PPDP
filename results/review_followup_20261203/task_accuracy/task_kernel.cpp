// Reuse the validated bit encoder, exact decoder and scalar checks.
#include "../../review_supplement_20261202/accuracy/accuracy_kernel.cpp"

extern "C" {
void project_f32(const float* activations, const float* weights, float* out,
                 int tokens, int channels, int features, int threads) {
#pragma omp parallel num_threads(threads)
  {
    accuracy_init();
#pragma omp for schedule(static)
    for (int index = 0; index < tokens * channels; ++index) {
      const float* a = activations + (index / channels) * features;
      const float* w = weights + (index % channels) * features;
      float accumulator = 0;
      for (int j = 0; j < features; ++j)
        accumulator = std::fma(a[j], w[j], accumulator);
      out[index] = accumulator;
    }
  }
}

void project_p32(const uint32_t* activations, const uint32_t* weights, float* out,
                 int tokens, int channels, int features, int threads) {
#pragma omp parallel num_threads(threads)
  {
    accuracy_init();
#pragma omp for schedule(static)
    for (int index = 0; index < tokens * channels; ++index) {
      const uint32_t* a = activations + (index / channels) * features;
      const uint32_t* w = weights + (index % channels) * features;
      posit32_t accumulator{0};
      for (int j = 0; j < features; ++j)
        accumulator = p32_mulAdd(posit32_t{a[j]}, posit32_t{w[j]}, accumulator);
      const uint32_t bits = accumulator.v;
      if (bits == 0x80000000) out[index] = std::numeric_limits<float>::quiet_NaN();
      else out[index] = float((bits >> 31 ? -1 : 1) *
          positive_posit(bits >> 31 ? uint32_t(0) - bits : bits, 32));
    }
  }
}

void project_i8(const int8_t* activations, const int8_t* weights, float* out,
                int tokens, int channels, int features, int threads,
                double activation_scale, const double* weight_scales) {
#pragma omp parallel num_threads(threads)
  {
    accuracy_init();
#pragma omp for schedule(static)
    for (int index = 0; index < tokens * channels; ++index) {
      const int channel = index % channels;
      const int8_t* a = activations + (index / channels) * features;
      const int8_t* w = weights + channel * features;
      int32_t accumulator = 0;
      for (int j = 0; j < features; ++j)
        accumulator += int32_t(a[j]) * int32_t(w[j]);
      out[index] = float((double(accumulator) * activation_scale) * weight_scales[channel]);
    }
  }
}
}
