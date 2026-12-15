// Filled by verify_robin.kernel from the SHA-256 pinned D3Q7 mass solver.
// Unit cross-section, translational symmetry in x and z, no advection.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <numeric>

using namespace std;
constexpr int QG = 7, capacity = 32;
using Pop = array<double, QG>;

/*EXTRACT_EQUILIBRIUM*/

inline void collide(const Pop& pop, Pop& post, const Pop& s, double C) {
    double mg[QG], Mg[QG];
    int l;
    /*EXTRACT_COLLISION*/
}

int main(int argc, char **argv) {
    if (argc != 9) return 2;
    const int N=atoi(argv[1]);
    const double DN=atof(argv[2]), da=atof(argv[3]);
    const bool pair=atoi(argv[4])!=0, link=atoi(argv[5])!=0;
    const int early=atoi(argv[6]), middle=atoi(argv[7]), end=atoi(argv[8]);
    if (N<2 || N>capacity || !(DN>0 && da>0) || !(2<early && early<middle && middle<end)) return 2;
    const double kelec=da*DN/N, Cinlet=1.0;
    const double odd=1.0/(4.0*DN+0.5), even=pair ? 2.0-odd : 1.0;
    const Pop rates{1.0,odd,odd,odd,even,even,even};
    array<Pop,capacity> f{}, post{};
    array<double,capacity> conc{};
    int negative_c=0, negative_q=0, negative_wall=0, overshoot=0;
    int first_negative_c=0, first_negative_q=0;
    double peak_residual=0, peak_defect=0, minimum=1e100, maximum=-1e100, min_q=1e100;
    cout << setprecision(17)
         << "step,k,odd,even,wall,q,inlet,rate,peak_residual,peak_defect,minimum,maximum,min_q,"
            "negative_c,negative_q,negative_wall,overshoot,first_negative_c,first_negative_q";
    for(int j=0;j<N;++j) cout << ",c" << j;
    cout << '\n';
    for (int step=1;step<=end;++step) {
        for (int j=0;j<N;++j) collide(f[j],post[j],rates,conc[j]);
        // Streamingg: stationary and +/-x, +/-z populations stay in this slice.
        // Only +y (3) and -y (4) travel between slices.
        for (int j=0;j<N;++j) {
            f[j]=post[j];
            if (j>0) f[j][3]=post[j-1][3];
            if (j<N-1) f[j][4]=post[j+1][4];
        }
        /*EXTRACT_INLET*/
        const double inlet=f[0][3]-post[0][4];
        const double C=conc[N-1], outgoing=post[N-1][3];
        double Cw=0, q=0;
        if (link) {
            Cw=2.0*outgoing/(kelec+0.25);
        } else {
            /*EXTRACT_OLD_WALL*/
        }
        /*EXTRACT_REACTION*/
        if (!isfinite(q) || !isfinite(Cw)) return 3;
        bool below=false, above=false;
        double change=0, max_change=0;
        for (int j=0;j<N;++j) {
            const double value=accumulate(f[j].begin(),f[j].end(),0.0);
            if (!isfinite(value)) return 3;
            const double dc=value-conc[j];
            change+=dc;
            max_change=max(max_change,abs(dc));
            conc[j]=value;
            minimum=min(minimum,value);
            maximum=max(maximum,value);
            below=below || value<0;
            above=above || value>Cinlet;
        }
        min_q=min(min_q,q);
        peak_defect=max(peak_defect,abs(q-kelec*Cw));
        peak_residual=max(peak_residual,abs(change-inlet+q));
        if (below && !first_negative_c) first_negative_c=step;
        if (q<0 && !first_negative_q) first_negative_q=step;
        negative_c+=below; negative_q+=(q<0); negative_wall+=(Cw<0); overshoot+=above;
        if (step==1 || step==2 || step==early || step==middle || step==end) {
            cout << step << ',' << kelec << ',' << odd << ',' << even << ',' << Cw << ','
                 << q << ',' << inlet << ',' << max_change*N*N/DN << ',' << peak_residual
                 << ',' << peak_defect << ',' << minimum << ',' << maximum << ',' << min_q
                 << ',' << negative_c << ',' << negative_q << ',' << negative_wall
                 << ',' << overshoot << ',' << first_negative_c << ',' << first_negative_q;
            for(int j=0;j<N;++j) cout << ',' << conc[j];
            cout << '\n';
        }
    }
}
