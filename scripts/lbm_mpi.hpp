#pragma once
// Shared 2-D LBM streaming, strip decomposition and single-owner field output.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <mpi.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <climits>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
constexpr double pi = 3.14159265358979323846;
enum { O, E, W, N, S, NE, SW, NW, SE, T0, TE, TW, TN, TS };
double number(const std::string& arg) {
    size_t parsed = 0;
    const double value = std::stod(arg, &parsed);
    if (parsed != arg.size() || !std::isfinite(value))
        throw std::runtime_error("Invalid numerical parameter");
    return value;
}

int whole(const std::string& arg, int limit) {
    const double value = number(arg);
    if (value < 1 || value > limit || std::trunc(value) != value)
        throw std::runtime_error("Invalid integer parameter");
    return static_cast<int>(value);
}

// Columns are stored contiguously, including one halo column at each end.
// Only populations with nonzero x velocity cross a rank boundary.
struct Strip {
    int nx, ny, rank, size, start, width;
    std::vector<double> send, recv;

    int first(int r) const { return (nx / size) * r + std::min(r, nx % size); }

    Strip(int x, int y, int id, int count)
        : nx(x), ny(y), rank(id), size(count), start(first(rank)),
          width(first(rank + 1) - start), send(4*y), recv(4*y) {}

    template<std::size_t Q>
    void exchange(std::vector<std::array<double,Q>>& cells) {
        static_assert(Q==5 || Q==9 || Q==14);
        constexpr int count = Q==5 ? 1 : (Q==9 ? 3 : 4);
        const int left = (rank + size - 1) % size, right = (rank + 1) % size;
        const int last = width * ny;
        if (size == 1) {
            std::copy_n(cells.begin() + last, ny, cells.begin());
            std::copy_n(cells.begin() + ny, ny, cells.begin() + last + ny);
            return;
        }
        auto transfer = [&](int from, int to, int dest, int source, int tag,
                            std::array<int, 4> dirs) {
            for (int y = 0; y < ny; ++y)
                for (int j = 0; j < count; ++j)
                    send[count*y + j] = cells[from + y][dirs[j]];
            MPI_Sendrecv(send.data(), count*ny, MPI_DOUBLE, dest, tag,
                         recv.data(), count*ny, MPI_DOUBLE, source, tag,
                         MPI_COMM_WORLD, MPI_STATUS_IGNORE);
            for (int y = 0; y < ny; ++y)
                for (int j = 0; j < count; ++j)
                    cells[to + y][dirs[j]] = recv[count*y + j];
        };
        transfer(last, 0, right, left, 1, {E, NE, SE, TE});
        transfer(ny, last + ny, left, right, 2, {W, NW, SW, TW});
    }

    template<std::size_t FieldsPerCell>
    void write_fields(const std::vector<std::array<double,FieldsPerCell>>& local,
                      const char* header) const {
        using Fields = std::array<double,FieldsPerCell>;
        static_assert(sizeof(Fields)==FieldsPerCell*sizeof(double));
        static_assert(FieldsPerCell<=4);
        std::vector<int> counts(size), offsets(size);
        for (int r = 0; r < size; ++r) {
            counts[r] = FieldsPerCell * ny * (first(r+1) - first(r));
            offsets[r] = FieldsPerCell * ny * first(r);
        }
        std::vector<Fields> field(rank == 0 ? nx*ny : 0);
        MPI_Gatherv(local.data(), counts[rank], MPI_DOUBLE, field.data(),
                    counts.data(), offsets.data(), MPI_DOUBLE, 0, MPI_COMM_WORLD);
        if (rank != 0) return;
        std::ofstream out;
        out.exceptions(std::ios::badbit | std::ios::failbit);
        out.open("field.csv");
        out << std::setprecision(17) << header << '\n';
        for (int y = 0; y < ny; ++y) {
            for (int x = 0; x < nx; ++x) {
                out << x << ',' << y;
                for (double value : field[x*ny + y]) out << ',' << value;
                out << '\n';
            }
        }
        out.close();
    }
};

// D2Q9 two-relaxation-time collision, halfway no slip, Guo body force.
// The odd relaxation rate fixes (tau_even - 1/2)(tau_odd - 1/2) = 3/16.
struct Momentum {
    double wp, wm;
    explicit Momentum(double nu)
        : wp(1/(0.5 + 3*nu)), wm(1/(0.5 + (3.0/16)/(3*nu))) {}

    template<class Cell>
    inline std::array<double,3> advance(const Cell* p, Cell& dst, int ny, int y,
                                        double fx, double fy) const {
        const bool bottom = y == 0, top = y == ny-1;
        const Cell& c = *p;
        // Pull streaming. Halfway bounce-back for no slip, anti-bounce-back
        // for the two prescribed wall temperatures (D2Q5 weights 1/3, 1/6).
        const double e = p[-ny][E], w = p[ny][W];
        const double n = bottom ? c[S] : p[-1][N], s = top ? c[N] : p[1][S];
        const double ne = bottom ? c[SW] : p[-ny-1][NE], sw = top ? c[NE] : p[ny+1][SW];
        const double nw = bottom ? c[SE] : p[ny-1][NW], se = top ? c[NW] : p[1-ny][SE];
        const double rho = c[O] + (e+w) + (n+s) + (ne+sw) + (nw+se);
        const double inv = 1.0/rho;
        const double ux = ((e-w) + (ne-sw) - (nw-se) + 0.5*fx) * inv;
        const double uy = ((n-s) + (ne-sw) + (nw-se) + 0.5*fy) * inv;
        const double u2 = ux*ux + uy*uy;
        if (!(rho > 0.5 && rho < 1.5 && u2 <= 0.03))
            throw std::runtime_error("Invalid field or Mach > 0.3. Check grid and lattice parameters.");

        const double base = wp*rho*(1 - 1.5*u2) - (1 - 0.5*wp)*3*(ux*fx + uy*fy);
        dst[O] = (1-wp)*c[O] + (4.0/9)*base;
        auto pair = [&](int i, double a, double b, double weight, double v, double force) {
            const double cv = 3*v, cf = 3*force;
            const double even = 0.5*(1-wp)*(a+b) + weight *
                (base + cv*(0.5*wp*rho*cv + (1 - 0.5*wp)*cf));
            const double odd = 0.5*(1-wm)*(a-b) + weight *
                (wm*rho*cv + (1 - 0.5*wm)*cf);
            dst[i] = even + odd;
            dst[i+1] = even - odd;
        };
        pair(E, e, w, 1.0/9, ux, fx);
        pair(N, n, s, 1.0/9, uy, fy);
        pair(NE, ne, sw, 1.0/36, ux+uy, fy+fx);
        pair(NW, nw, se, 1.0/36, uy-ux, fy-fx);

        return {ux, uy, rho};
    }
};
} // namespace
