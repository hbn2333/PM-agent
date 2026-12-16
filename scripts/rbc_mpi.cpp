// Rayleigh-Benard convection in lattice units. X is periodic, with isothermal,
// stationary plates half a lattice link below and above the fluid nodes.
#include "lbm_mpi.hpp"

namespace {
using Cell = std::array<double, 14>;
using Fields = std::array<double, 4>;  // T, ux, uy, rho
struct Model {
    double alpha, buoyancy, wt, fx, nu;
    Momentum momentum;
    Model(int ny, double ra, double pr, double a, double force)
        : alpha(a), buoyancy(ra*pr*a*a/(double(ny)*ny*ny)),
          wt(1/(0.5 + 3*a)), fx(force), nu(pr*a), momentum(pr*a) {}

    inline Fields advance(const Cell* p, Cell& dst, int ny, int y, double conduction) const {
        const bool bottom = y == 0, top = y == ny-1;
        const Cell& c = *p;
        // Pull streaming. Halfway bounce-back for no slip, anti-bounce-back
        // for the two prescribed wall temperatures (D2Q5 weights 1/3, 1/6).
        const double te = p[-ny][TE], tw = p[ny][TW];
        const double tn = bottom ? 1.0/3-c[TS] : p[-1][TN], ts = top ? -c[TN] : p[1][TS];
        const double t = c[T0] + (te + tw) + (tn + ts);
        if (!(t > -0.5 && t < 1.5)) throw std::runtime_error("Invalid temperature");
        // Absorb the hydrostatic force of the linear profile in the pressure.
        const auto [ux,uy,rho] = momentum.advance(p, dst, ny, y, fx, buoyancy*(t-conduction));
        const double m = wt*t/6;
        dst[T0] = (1-wt)*c[T0] + 2*m;
        dst[TE] = (1-wt)*te + m*(1 + 3*ux);
        dst[TW] = (1-wt)*tw + m*(1 - 3*ux);
        dst[TN] = (1-wt)*tn + m*(1 + 3*uy);
        dst[TS] = (1-wt)*ts + m*(1 - 3*uy);
        return {t, ux, uy, rho};
    }

    void solve(Strip strip, int steps, int interval) const {
        const int nx = strip.nx, ny = strip.ny;
        std::vector<Cell> curr((strip.width + 2)*ny), next(curr.size());
        std::vector<Fields> local(strip.width*ny);
        std::vector<double> conduction(ny);
        for (int y = 0; y < ny; ++y) conduction[y] = 1 - (y + 0.5)/ny;
        for (int x = 0; x < strip.width; ++x) {
            const double seed = buoyancy ? 0.001 * std::sin(2*pi*(strip.start+x+0.5)/nx) : 0;
            for (int y = 0; y < ny; ++y) {
                const double t = conduction[y] + seed*std::sin(pi*(y+0.5)/ny);
                // Exact post-collision distributions of the linear conduction state.
                const double q = (1/wt - 1)/(6*ny);
                curr[(x+1)*ny+y] = {4./9, 1./9+fx/6, 1./9-fx/6, 1./9, 1./9,
                                    1./36+fx/24, 1./36-fx/24, 1./36-fx/24, 1./36+fx/24,
                                    t/3, t/6, t/6, t/6+q, t/6-q};
            }
        }
        std::ofstream monitor;
        if (strip.rank == 0) {
            monitor.exceptions(std::ios::badbit | std::ios::failbit);
            monitor.open("monitor.csv");
            monitor << std::setprecision(17)
                    << "step,nu_bottom,nu_top,max_speed,mass_error";
            if (fx) monitor << ",mean_speed,measured_re";
            monitor << std::endl;
        }
        for (int step = 1; step <= steps; ++step) {
            const bool sample = step % interval == 0 || step == steps;
            strip.exchange(curr);
            double sums[4] = {}, vmax2 = 0;
            for (int x = 0; x < strip.width; ++x) {
                const int base = (x+1)*ny;
                for (int y = 0; y < ny; ++y) {
                    const int i = base + y;
                    const Fields f = advance(&curr[i], next[i], ny, y, conduction[y]);
                    if (sample) {
                        if (step == steps) local[x*ny+y] = f;
                        sums[2] += f[3];
                        sums[3] += f[1];
                        vmax2 = std::max(vmax2, f[1]*f[1] + f[2]*f[2]);
                    }
                }
                if (sample) {
                    // Upward heat transferred on the two actual wall links in this step.
                    sums[0] += 1.0/3 - 2*curr[base][TS];
                    sums[1] += 2*curr[base+ny-1][TN];
                }
            }
            curr.swap(next);
            if (!sample) continue;
            double total[4], peak;
            MPI_Reduce(sums, total, 4, MPI_DOUBLE, MPI_SUM, 0, MPI_COMM_WORLD);
            MPI_Reduce(&vmax2, &peak, 1, MPI_DOUBLE, MPI_MAX, 0, MPI_COMM_WORLD);
            int stop = 0;
            if (strip.rank == 0) {
                const double scale = ny/(alpha*nx);
                monitor << step << ',' << total[0]*scale << ',' << total[1]*scale << ','
                        << std::sqrt(peak) << ',' << std::abs(total[2]/(nx*ny)-1);
                if (fx) {
                    const double mean = total[3]/(nx*ny);
                    monitor << ',' << mean << ',' << mean*ny/nu;
                }
                monitor << std::endl;
                stop = std::ifstream("STOP").good();
            }
            MPI_Bcast(&stop, 1, MPI_INT, 0, MPI_COMM_WORLD);
            if (stop) return;
        }
        strip.write_fields(local, "x,y,temperature,ux,uy,rho");
    }
};
}  // namespace

int main(int argc, char** argv) {
    MPI_Init(&argc, &argv);
    int rank, size;
    MPI_Comm_rank(MPI_COMM_WORLD, &rank);
    MPI_Comm_size(MPI_COMM_WORLD, &size);
    try {
        if (argc != 8 && argc != 9)
            throw std::runtime_error("Expected nx ny steps ra pr alpha [force] interval");
        const int nx = whole(argv[1], INT_MAX), ny = whole(argv[2], INT_MAX);
        const int steps = whole(argv[3], 500000), interval = whole(argv[argc-1], steps);
        const double ra = number(argv[4]), pr = number(argv[5]), alpha = number(argv[6]);
        const double force = argc == 9 ? number(argv[7]) : 0;
        if (nx < 4 || ny < 4 || size > nx/4 || nx > INT_MAX/4/ny || ra < 0 || ra > 1e6 || pr < 0.1 || pr > 10 ||
            alpha < 0.002 || alpha > 0.1 || pr*alpha < 0.002 || pr*alpha > 0.5 || force < 0 ||
            force*ny*ny/(12*pr*alpha) > 0.0400001)
            throw std::runtime_error("Unsupported grid, partition or fluid parameters");
        Model(ny, ra, pr, alpha, force).solve(Strip(nx, ny, rank, size), steps, interval);
    } catch (const std::exception& error) {
        std::cerr << "Rank " << rank << ": " << error.what() << std::endl;
        MPI_Abort(MPI_COMM_WORLD, 1);
        return 1;
    }
    MPI_Finalize();
    return 0;
}
