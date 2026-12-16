// Single-drive periodic D3Q19. Reuse the reviewed TRT/Guo collision and
// opposite-direction convention verbatim; its standalone driver is not called.
#include "lbm_mpi.hpp"
#define main standalone_pore_driver
#include "pore_flow.cpp"
#undef main

namespace {
struct Slab {
    int n, rank, ranks, plane, first, depth;
    std::vector<double> send,recv;

    int start(int r) const { return (n/ranks)*r+std::min(r,n%ranks); }

    Slab(int size,int id,int count)
        : n(size),rank(id),ranks(count),plane(n*n),first(start(rank)),depth(start(rank+1)-first),
          send(5*plane),recv(5*plane) {
        if (19LL*plane*(depth+2)>INT_MAX)
            throw std::runtime_error("Local velocity links exceed 32-bit indices");
    }

    std::vector<unsigned char> read_mask() const {
        std::vector<unsigned char> mask((depth+2)*plane);
        std::ifstream in("mask.raw",std::ios::binary);
        in.exceptions(std::ios::badbit|std::ios::failbit);
        for (int k=0;k<depth+2;++k) {
            const int z=(first+k-1+n)%n;
            in.seekg(z*plane);
            in.read(reinterpret_cast<char*>(mask.data()+k*plane),plane);
        }
        return mask;
    }

    void exchange(std::vector<double>& f) {
        if (ranks==1) {
            std::copy_n(f.data()+19*plane*depth,19*plane,f.data());
            std::copy_n(f.data()+19*plane,19*plane,f.data()+19*plane*(depth+1));
            return;
        }
        // Five links of D3Q19 cross each z face. Keep local x,y order;
        // diagonal shifts are applied by each receiver's own pull map.
        const int up=(rank+1)%ranks, down=(rank+ranks-1)%ranks;
        for (int dir=0;dir<2;++dir) {
            const int src=dir?down:up, from=dir?up:down;
            const int src_plane=dir?1:depth, dst_plane=dir?depth+1:0;
            const std::array<int,5> q={5+dir,11+dir,14-dir,15+dir,18-dir};
            for (int i=0;i<plane;++i)
                for (int k=0;k<5;++k)
                    send[5*i+k]=f[19*(src_plane*plane+i)+q[k]];
            MPI_Sendrecv(send.data(),5*plane,MPI_DOUBLE,src,dir,
                         recv.data(),5*plane,MPI_DOUBLE,from,dir,
                         MPI_COMM_WORLD,MPI_STATUS_IGNORE);
            for (int i=0;i<plane;++i)
                for (int k=0;k<5;++k)
                    f[19*(dst_plane*plane+i)+q[k]]=recv[5*i+k];
        }
    }

    void save(const std::vector<Vec>& field) const {
        static_assert(sizeof(Vec)==3*sizeof(double));
        std::vector<int> counts(ranks), offsets(ranks);
        for (int r=0;r<ranks;++r) {
            counts[r]=3*plane*(start(r+1)-start(r));
            offsets[r]=3*plane*start(r);
        }
        std::vector<Vec> full(rank==0 ? plane*n : 0);
        MPI_Gatherv(field.data(),counts[rank],MPI_DOUBLE,full.data(),counts.data(),
                    offsets.data(),MPI_DOUBLE,0,MPI_COMM_WORLD);
        if (rank) return;
        std::ofstream file("velocity.raw",std::ios::binary);
        file.exceptions(std::ios::badbit|std::ios::failbit);
        file.write(reinterpret_cast<const char*>(full.data()),full.size()*sizeof(Vec));
        file.close();
    }
};

void solve(Slab slab,int steps,int interval,int axis,double force,double pitch_mm) {
    const int n=slab.n, plane=slab.plane, volume=n*plane;
    const auto mask=slab.read_mask();
    std::vector<int> fluid;
    for (int i=plane;i<(slab.depth+1)*plane;++i) if (!mask[i]) fluid.push_back(i);
    int local=static_cast<int>(fluid.size()), active=0;
    MPI_Allreduce(&local,&active,1,MPI_INT,MPI_SUM,MPI_COMM_WORLD);
    if (!active || active==volume) throw std::runtime_error("Invalid Kelvin geometry");
    Vec g{};
    g[axis]=force;
    double cg[9];
    for (int i=0;i<9;++i) cg[i]=3*dot(e[i],g);
    std::vector<double> curr(19*mask.size()),next(curr.size());
    std::vector<Links> src(local);
    std::vector<int> section(local);
    std::vector<Vec> velocity(slab.depth*plane);
    for (int i=0;i<local;++i) {
        const int j=fluid[i], x=j%n, y=j/n%n, k=j/plane;
        section[i]=axis==0?x:(axis==1?y:slab.first+k-1);
        curr[19*j]=1./3;
        for (int q=0;q<18;++q) {
            const int p=q/2,sign=q%2?-1:1;
            const int xx=(x-sign*e[p][0]+n)%n,yy=(y-sign*e[p][1]+n)%n;
            const int kk=k-sign*e[p][2];
            const int upstream=xx+n*yy+plane*kk;
            src[i][q]=mask[upstream]?19*j+1+(q^1):19*upstream+1+q;
            curr[19*j+1+q]=weight(p)*(1.+.5*sign*cg[p]);
        }
    }
    std::ofstream log;
    if (!slab.rank) {
        log.exceptions(std::ios::badbit|std::ios::failbit);
        log.open("monitor.csv");
        log << std::setprecision(17)
            << "step,mean_velocity,mass_error,density_error,drift,max_speed,flux_spread,k_m2"
            << std::endl;
    }
    std::vector<double> flux(n),total_flux(n);
    for (int step=1;step<=steps;++step) {
        slab.exchange(curr);
        const bool sample=step%interval==0 || step==steps;
        double sums[4]={}, peaks[2]={};
        if (sample) std::fill(flux.begin(),flux.end(),0.);
        for (int i=0;i<local;++i) {
            const int j=fluid[i];
            Snapshot s;
            collide(curr.data(),&next[19*j],src[i],curr[19*j],g,cg,sample?&s:nullptr);
            if (!sample) continue;
            if (!(s.rho>0 && std::isfinite(s.rho))) throw std::runtime_error("Nonphysical density");
            auto& u=velocity[j-plane];
            double speed2=0;
            for (int d=0;d<3;++d) {
                const double delta=s.u[d]-u[d];
                sums[2]+=delta*delta;
                speed2+=s.u[d]*s.u[d];
            }
            if (!(speed2<=.03)) throw std::runtime_error("Invalid velocity or Mach above 0.3");
            u=s.u;
            sums[0]+=s.rho-1;
            sums[1]+=u[axis];
            sums[3]+=speed2;
            peaks[0]=std::max(peaks[0],std::abs(s.rho-1));
            peaks[1]=std::max(peaks[1],speed2);
            flux[section[i]]+=u[axis];
        }
        curr.swap(next);
        if (!sample) continue;
        double total[4],peak[2];
        MPI_Reduce(sums,total,4,MPI_DOUBLE,MPI_SUM,0,MPI_COMM_WORLD);
        MPI_Reduce(peaks,peak,2,MPI_DOUBLE,MPI_MAX,0,MPI_COMM_WORLD);
        MPI_Reduce(flux.data(),total_flux.data(),n,MPI_DOUBLE,MPI_SUM,0,MPI_COMM_WORLD);
        int stop=0;
        if (!slab.rank) {
            const double mean=total[1]/volume, dx=pitch_mm*1e-3/n;
            double spread=0;
            for (double f:total_flux)
                spread=std::max(spread,std::abs(f/plane-mean)/std::max(std::abs(mean),1e-30));
            log << step << ',' << mean << ',' << std::abs(total[0]/active) << ',' << peak[0]
                << ',' << std::sqrt(total[2]/std::max(total[3],1e-28*active))
                << ',' << std::sqrt(peak[1]) << ',' << spread << ',' << nu*mean/force*dx*dx
                << std::endl;
            stop=std::ifstream("STOP").good();
        }
        MPI_Bcast(&stop,1,MPI_INT,0,MPI_COMM_WORLD);
        if (stop) return;
    }
    slab.save(velocity);
}
}

int main(int argc,char** argv) {
    MPI_Init(&argc,&argv);
    int rank,ranks;
    MPI_Comm_rank(MPI_COMM_WORLD,&rank);
    MPI_Comm_size(MPI_COMM_WORLD,&ranks);
    try {
        if (argc!=8) throw std::runtime_error("Expected size size steps axis force pitch_mm interval");
        const int n=whole(argv[1],INT_MAX),steps=whole(argv[3],500000),interval=whole(argv[7],steps);
        const double axis=number(argv[4]),force=number(argv[5]),pitch=number(argv[6]);
        if (n!=whole(argv[2],INT_MAX) || n<4 || n>INT_MAX/3/n/n || ranks>n/4 ||
            axis<0 || axis>2 || axis!=std::floor(axis) || force<=0 || force>1e-4 || pitch<=0)
            throw std::runtime_error("Invalid Kelvin parameters");
        solve(Slab(n,rank,ranks),steps,interval,static_cast<int>(axis),force,pitch);
    } catch (const std::exception& ex) {
        std::cerr << "Rank " << rank << ": " << ex.what() << std::endl;
        MPI_Abort(MPI_COMM_WORLD,1);
        return 1;
    }
    MPI_Finalize();
    return 0;
}
