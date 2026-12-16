// D2Q5 BGK, horizontal periodicity, halfway Dirichlet walls. The transported
// variable is concentration, temperature or enthalpy H=T+L*f, initially zero.
#include "lbm_mpi.hpp"

namespace {
using Cell = std::array<double, 5>;
using Fields = std::array<double, 2>;  // concentration or T, liquid fraction

struct Scalar {
    double omega, latent;

    // Isothermal phase change at Tm=0.5, unit sensible heat capacity on each
    // side. Only the moving populations transport T. Latent energy stays local.
    inline Fields advance(const Cell* p, Cell& dst, int ny, int y) const {
        const Cell& c = *p;
        const double e = p[-ny][E], w = p[ny][W];
        const double n = y == 0 ? 1.0/3 - c[S] : p[-1][N];
        const double s = y == ny-1 ? -c[N] : p[1][S];
        const double h = c[O] + (e+w) + (n+s);
        double value = h, liquid = 0;
        if (latent > 0 && h > 0.5) {
            if (h >= 0.5 + latent) {
                liquid = 1;
                value = h-latent;
            } else {
                liquid = (h-0.5)/latent;
                value = 0.5;
            }
        }
        if (!(value > -0.5 && value < 1.5))
            throw std::runtime_error("Invalid scalar field. Check diffusivity and resolution.");
        // Rest equilibrium is H-2*T/3. Compute the rest distribution by
        // conservation instead of relaxing a potentially large latent term.
        const double m = omega*value/6;
        dst[E] = (1-omega)*e + m;
        dst[W] = (1-omega)*w + m;
        dst[N] = (1-omega)*n + m;
        dst[S] = (1-omega)*s + m;
        dst[O] = h - ((dst[E]+dst[W]) + (dst[N]+dst[S]));
        return {value,liquid};
    }

    void solve(Strip strip, int steps, int interval) const {
        const int nx = strip.nx, ny = strip.ny;
        std::vector<Cell> curr((strip.width + 2)*ny), next(curr.size());
        std::vector<Fields> field(strip.width*ny);
        std::ofstream monitor;
        if (strip.rank == 0) {
            monitor.exceptions(std::ios::badbit | std::ios::failbit);
            monitor.open("monitor.csv");
            monitor << std::setprecision(17)
                    << "step,mean,lower_flux,upper_flux,balance_error,linear_error,liquid_fraction"
                    << std::endl;
        }
        double net = 0, compensation = 0;
        for (int step=1; step<=steps; ++step) {
            const bool sample = step%interval==0 || step==steps;
            strip.exchange(curr);
            double lower = 0, upper = 0, sum = 0, liquid = 0, deviation = 0;
            for (int x=0; x<strip.width; ++x) {
                const int base = (x+1)*ny;
                // Upward transfers across actual wall links, every step.
                lower += 1.0/3 - 2*curr[base][S];
                upper += 2*curr[base+ny-1][N];
                for (int y=0; y<ny; ++y) {
                    const int i = base+y;
                    const Fields f = advance(&curr[i],next[i],ny,y);
                    if (sample) {
                        if (step == steps) field[x*ny+y] = f;
                        sum += f[0];
                        liquid += f[1];
                        // Distance from eventual steady state, not transient truncation error.
                        deviation = std::max(deviation, std::abs(f[0]-(1-(y+0.5)/ny)));
                    }
                }
            }
            curr.swap(next);
            const double increment = (lower-upper) - compensation;
            const double accumulated = net + increment;
            compensation = (accumulated-net) - increment;
            net = accumulated;
            if (!sample) continue;
            double local[] = {sum,liquid,lower,upper,net}, total[5], worst;
            MPI_Reduce(local,total,5,MPI_DOUBLE,MPI_SUM,0,MPI_COMM_WORLD);
            MPI_Reduce(&deviation,&worst,1,MPI_DOUBLE,MPI_MAX,0,MPI_COMM_WORLD);
            int stop = 0;
            if (strip.rank == 0) {
                const double volume = double(nx)*ny;
                const double stored = total[0] + latent*total[1];
                // Initial inventory is zero. Use a unit floor when net input is tiny.
                const double balance = std::abs(stored-total[4])/std::max(1.0,std::abs(total[4]));
                if (!std::isfinite(balance))
                    throw std::runtime_error("Non-finite scalar budget");
                monitor << step << ',' << total[0]/volume << ',' << total[2]/nx << ','
                        << total[3]/nx << ',' << balance << ',' << worst << ','
                        << total[1]/volume << std::endl;
                stop = std::ifstream("STOP").good();
            }
            MPI_Bcast(&stop,1,MPI_INT,0,MPI_COMM_WORLD);
            if (stop) return;
        }
        strip.write_fields(field,"x,y,value,liquid");
    }
};
} // namespace

int main(int argc, char** argv) {
    MPI_Init(&argc,&argv);
    int rank, size;
    MPI_Comm_rank(MPI_COMM_WORLD,&rank);
    MPI_Comm_size(MPI_COMM_WORLD,&size);
    try {
        if (argc != 7) throw std::runtime_error("Expected nx ny steps diffusivity latent interval");
        const int nx = whole(argv[1],INT_MAX), ny = whole(argv[2],INT_MAX);
        const int steps = whole(argv[3],500000), interval = whole(argv[6],steps);
        const double diffusivity = number(argv[4]), latent = number(argv[5]);
        if (nx < 4 || ny < 4 || size > nx/4 || nx > INT_MAX/4/ny ||
            diffusivity < 0.005 || diffusivity > 0.3 ||
            (latent != 0 && (latent < 0.01 || latent > 100)))
            throw std::runtime_error("Unsupported grid, partition or scalar parameters");
        Scalar{1/(0.5+3*diffusivity),latent}.solve(Strip(nx,ny,rank,size),steps,interval);
    } catch (const std::exception& error) {
        std::cerr << "Rank " << rank << ": " << error.what() << std::endl;
        MPI_Abort(MPI_COMM_WORLD,1);
        return 1;
    }
    MPI_Finalize();
    return 0;
}
