// Periodic D3Q19, TRT collision, Guo acceleration, link-wise halfway bounce-back.
// Input and output files are local to one private working directory.
#include <algorithm>
#include <array>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <vector>

using Vec = std::array<double, 3>;
using Site = std::array<int, 3>;
using Links = std::array<int, 18>;
constexpr Site e[9] = {
    {1,0,0}, {0,1,0}, {0,0,1}, {1,1,0}, {1,-1,0},
    {1,0,1}, {1,0,-1}, {0,1,1}, {0,1,-1}
};
constexpr double nu = 0.2;
constexpr double wp = 1.0 / (0.5 + 3.0 * nu);
constexpr double wm = 1.0 / (0.5 + (3.0 / 16.0) / (3.0 * nu));
constexpr double cp = 1.0 - wp / 2, cm = 1.0 - wm / 2;
constexpr double weight(int p) { return p < 3 ? 1.0 / 18 : 1.0 / 36; }
inline double dot(const Site &c, const Vec &v) {
    return c[0]*v[0] + c[1]*v[1] + c[2]*v[2];
}

struct Snapshot {
    double rho;
    Vec u;
};

// old contains post-collision populations. Pull opposite pairs and split them
// into their even and odd parts. No two threads write to the same fluid site.
inline void collide(const double *old, double *dst, const Links &src,
                    double rest, const Vec &g, const double *cg, Snapshot *sample) {
    double s[9], d[9], rho = rest;
    Vec j{};
    #pragma GCC unroll 9
    for (int p = 0; p < 9; ++p) {
        const double a = old[src[2*p]], b = old[src[2*p+1]];
        s[p] = 0.5 * (a+b);
        d[p] = 0.5 * (a-b);
        rho += a+b;
        for (int k = 0; k < 3; ++k) j[k] += (a-b)*e[p][k];
    }
    Vec u;
    double u2 = 0, ug = 0;
    const double inv = 1.0/rho;
    for (int k = 0; k < 3; ++k) {
        u[k] = j[k]*inv + 0.5*g[k];
        u2 += u[k]*u[k];
        ug += u[k]*g[k];
    }
    if (sample) *sample = {rho, u};
    // cu and cg include the factor 1/c_s^2 = 3. Guo's even and odd
    // contributions receive the distinct TRT prefactors cp and cm.
    const double base = wp*(1.0 - 1.5*u2) - 3.0*cp*ug;
    dst[0] = (1.0-wp)*rest + rho/3.0*base;
    #pragma GCC unroll 9
    for (int p = 0; p < 9; ++p) {
        const double cu = 3.0*dot(e[p], u);
        const double wr = weight(p)*rho;
        const double even = (1.0-wp)*s[p] + wr*(base + cu*(0.5*wp*cu + cp*cg[p]));
        const double odd = (1.0-wm)*d[p] + wr*(wm*cu + cm*cg[p]);
        dst[1+2*p] = even + odd;
        dst[2+2*p] = even - odd;
    }
}

int main() try {
    int nx, ny, nz, axis, steps, interval;
    double force;
    std::ifstream in("case.txt");
    if (!(in >> nx >> ny >> nz >> axis >> force >> steps >> interval) ||
        nx < 1 || ny < 1 || nz < 1 ||
        ((nx > 48 || ny > 48 || nz > 48) && !(nx == 64 && ny == 64 && nz == 64)) ||
        axis < 0 || axis > 2 || !std::isfinite(force) ||
        std::abs(force) < 1e-12 || std::abs(force) > 1e-4 ||
        steps < 1 || steps > 20000 || interval < 1 || interval > steps ||
        (steps + interval - 1)/interval > 1000)
        throw std::runtime_error("Invalid case parameters");
    const int volume = nx*ny*nz;
    const Site size{nx, ny, nz};
    std::vector<unsigned char> mask(volume);
    std::ifstream raw("mask.raw", std::ios::binary);
    if (!raw.read(reinterpret_cast<char*>(mask.data()), volume) || raw.peek() != EOF ||
        *std::max_element(mask.begin(), mask.end()) > 1)
        throw std::runtime_error("Invalid binary mask");

    std::vector<int> index(volume, -1);
    std::vector<Site> site;
    for (int i = 0; i < volume; ++i) if (mask[i] == 0) {
        index[i] = static_cast<int>(site.size());
        site.push_back({i%nx, i/nx%ny, i/(nx*ny)});
    }
    const int n = static_cast<int>(site.size());
    if (!n) throw std::runtime_error("No fluid cells");
    const int threads = n < 2048 ? 1 : 4;
    std::cout << "fluid=" << n << " total=" << volume << " threads_requested=" << threads << '\n';
    Vec g{};
    g[axis] = force;
    double cg[9];
    for (int p = 0; p < 9; ++p) cg[p] = 3.0*dot(e[p], g);
    std::vector<Links> src(n);
    std::vector<double> old(19*n), next(19*n);
    for (int i = 0; i < n; ++i) {
        old[19*i] = 1.0/3;
        for (int q = 0; q < 18; ++q) {
            const int p = q/2, sign = q%2 == 0 ? 1 : -1;
            Site from;
            for (int k = 0; k < 3; ++k)
                from[k] = (site[i][k] - sign*e[p][k] + size[k]) % size[k];
            const int j = index[from[0] + nx*(from[1] + ny*from[2])];
            // A solid upstream neighbour reflects the local outgoing population.
            src[i][q] = j < 0 ? 19*i + 1 + (q^1) : 19*j + 1 + q;
            // Post-collision initial state at rest, with +g/2 raw momentum.
            old[19*i+1+q] = weight(p)*(1.0 + 0.5*sign*cg[p]);
        }
    }
    std::vector<Snapshot> sample(n);
    std::vector<Vec> previous(n);
    std::ofstream csv("monitor.csv");
    csv.exceptions(std::ios::failbit | std::ios::badbit);
    csv << std::setprecision(17)
        << "step,mean_velocity,mass_error,density_error,drift,max_speed,flux_min,flux_max\n";
    int stable = 0;
    for (int step = 1; step <= steps; ++step) {
        const bool monitor = step%interval == 0 || step == steps;
        #pragma omp parallel for num_threads(threads) schedule(static) if(threads > 1)
        for (int i = 0; i < n; ++i)
            collide(old.data(), &next[19*i], src[i], old[19*i], g, cg,
                    monitor ? &sample[i] : nullptr);
        old.swap(next);
        if (!monitor) continue;
        // Fixed reduction order keeps the stopping decision deterministic.
        long double mass = 0;
        double density_error = 0, norm = 0, delta = 0, max2 = 0, sum = 0;
        std::vector<double> flux(size[axis]);
        for (int i = 0; i < n; ++i) {
            const auto &[rho, u] = sample[i];
            if (!(rho > 0) || !std::isfinite(rho))
                throw std::runtime_error("Non-positive or non-finite density");
            mass += rho;
            density_error = std::max(density_error, std::abs(rho-1));
            sum += u[axis];
            flux[site[i][axis]] += u[axis];
            double u2 = 0;
            for (int k = 0; k < 3; ++k) {
                const double diff = u[k]-previous[i][k];
                delta += diff*diff;
                u2 += u[k]*u[k];
            }
            norm += u2;
            max2 = std::max(max2, u2);
            previous[i] = u;
        }
        if (!std::isfinite(norm) || !std::isfinite(delta))
            throw std::runtime_error("Non-finite velocity norm");
        const double mean = sum/volume;
        const double drift = std::sqrt(delta/std::max(norm, 1e-28*n));
        const auto [lo, hi] = std::minmax_element(flux.begin(), flux.end());
        const double area = volume/size[axis];
        csv << step << ',' << mean << ',' << std::abs(mass/n-1) << ',' << density_error
            << ',' << drift << ',' << std::sqrt(max2) << ',' << *lo/area << ',' << *hi/area
            << std::endl;
        if (step%interval == 0 && drift < 1e-6 && std::abs(mean) > 1e-14) ++stable;
        else stable = 0;
        if (stable == 2) break;
    }
    std::ofstream field("velocity.raw", std::ios::binary);
    field.exceptions(std::ios::failbit | std::ios::badbit);
    const Vec zero{};
    for (const int i : index) {
        const Vec &u = i < 0 ? zero : previous[i];
        field.write(reinterpret_cast<const char*>(u.data()), 3*sizeof(double));
    }
    field.close();
    return 0;
} catch (const std::exception &error) {
    std::cerr << error.what() << '\n';
    return 1;
}
