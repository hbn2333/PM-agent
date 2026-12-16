// Plane Poiseuille flow in lattice units. Constant body force, periodic x,
// stationary halfway walls. Start from rest, without seeding the exact solution.
#include "lbm_mpi.hpp"

namespace {
using Cell = std::array<double,9>;
using Fields = std::array<double,3>;  // ux, uy, rho

void solve(Strip strip, int steps, double nu, double umax, int interval) {
    const int nx=strip.nx, ny=strip.ny;
    const double fx=8*nu*umax/(double(ny)*ny);
    const Momentum momentum(nu);
    // Post-collision state with the first half-force already applied.
    const Cell rest={4./9, 1./9+fx/6, 1./9-fx/6, 1./9, 1./9,
                     1./36+fx/24, 1./36-fx/24, 1./36-fx/24, 1./36+fx/24};
    std::vector<Cell> curr((strip.width+2)*ny,rest), next(curr.size());
    std::vector<Fields> last(strip.width*ny);
    std::vector<double> exact(ny);
    for (int y=0; y<ny; ++y) {
        const double s=(y+0.5)/ny;
        exact[y]=4*umax*s*(1-s);
    }
    std::ofstream monitor;
    if (!strip.rank) {
        monitor.exceptions(std::ios::badbit|std::ios::failbit);
        monitor.open("monitor.csv");
        monitor << std::setprecision(17)
                << "step,max_speed,mean_speed,flow_rate,profile_error,mass_error,residual" << std::endl;
    }
    for (int step=1; step<=steps; ++step) {
        const bool sample=step%interval==0 || step==steps;
        strip.exchange(curr);
        double sums[6]={}, peak=0;
        for (int x=0; x<strip.width; ++x) {
            const int base=(x+1)*ny;
            for (int y=0; y<ny; ++y) {
                const int i=base+y;
                const Fields f=momentum.advance(&curr[i],next[i],ny,y,fx,0.);
                if (!sample) continue;
                auto& previous=last[x*ny+y];
                const auto [u,v,rho]=f;
                const double err=u-exact[y],du=u-previous[0],dv=v-previous[1];
                sums[0]+=u;
                sums[1]+=rho-1;
                sums[2]+=err*err;
                sums[3]+=exact[y]*exact[y];
                sums[4]+=du*du+dv*dv;
                sums[5]+=u*u+v*v;
                peak=std::max(peak,u);
                previous=f;
            }
        }
        curr.swap(next);
        if (!sample) continue;
        double total[6],maximum;
        MPI_Reduce(sums,total,6,MPI_DOUBLE,MPI_SUM,0,MPI_COMM_WORLD);
        MPI_Reduce(&peak,&maximum,1,MPI_DOUBLE,MPI_MAX,0,MPI_COMM_WORLD);
        int stop=0;
        if (!strip.rank) {
            const double rate=total[0]/nx;
            monitor << step << ',' << maximum << ',' << rate/ny << ',' << rate << ','
                    << std::sqrt(total[2]/total[3]) << ',' << std::abs(total[1]/(nx*ny))
                    << ',' << std::sqrt(total[4]/total[5]) << std::endl;
            stop=std::ifstream("STOP").good();
        }
        MPI_Bcast(&stop,1,MPI_INT,0,MPI_COMM_WORLD);
        if (stop) return;
    }
    strip.write_fields(last,"x,y,ux,uy,rho");
}
} // namespace

int main(int argc,char** argv) {
    MPI_Init(&argc,&argv);
    int rank,size;
    MPI_Comm_rank(MPI_COMM_WORLD,&rank);
    MPI_Comm_size(MPI_COMM_WORLD,&size);
    try {
        if (argc!=7) throw std::runtime_error("Expected nx ny steps nu umax interval");
        const int nx=whole(argv[1],INT_MAX),ny=whole(argv[2],INT_MAX);
        const int steps=whole(argv[3],500000),interval=whole(argv[6],steps);
        const double nu=number(argv[4]),umax=number(argv[5]);
        if (nx<4 || ny<4 || size>nx/4 || nx>INT_MAX/4/ny || nu<.02 || nu>.3 || umax<.001 || umax>.08)
            throw std::runtime_error("Unsupported grid, partition, viscosity or speed");
        solve(Strip(nx,ny,rank,size),steps,nu,umax,interval);
    } catch (const std::exception& error) {
        std::cerr << "Rank " << rank << ": " << error.what() << std::endl;
        MPI_Abort(MPI_COMM_WORLD,1);
        return 1;
    }
    MPI_Finalize();
    return 0;
}
