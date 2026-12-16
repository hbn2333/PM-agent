import com.comsol.model.*;
import com.comsol.model.util.*;
import java.io.*;

/* Steady 2D finite elements. Coefficients and coordinates are SI numbers, per
   metre out of the plane. u is axial velocity (m/s) or a temperature rise (K).
   Only validated numeric literals are substituted by the local runner. */
public class PmMacro {
    static final double[] P = { /*PM_INPUTS_SI*/ };
    static final int conduction=0, flow=1, channel=2;

    static int edge(Model m, String name, double xmin, double xmax, double ymin, double ymax) {
        var c=m.component("c1");
        c.selection().create(name,"Box");
        var sel=c.selection(name);
        double tol=Math.min(P[1],P[2])*1e-6;
        sel.set("entitydim",1);
        sel.set("condition","allvertices");
        sel.set("xmin",xmin-tol);
        sel.set("xmax",xmax+tol);
        sel.set("ymin",ymin-tol);
        sel.set("ymax",ymax+tol);
        int[] ids=sel.entities();
        if (ids.length!=1) throw new IllegalStateException("Invalid selection "+name);
        String op=name+"Int";
        c.cpl().create(op,"Integration");
        c.cpl(op).selection().geom("g1",1);
        c.cpl(op).selection().set(ids[0]);
        return ids[0];
    }

    // Align both edges of a partial-width heater exactly with mesh lines.
    // The positions are symmetric in case the mapped edge is reversed.
    static double[] positions(int nx, double fraction) {
        double a=(1-fraction)/2;
        int side=Math.max(1,Math.min((nx-1)/2,(int)Math.round(nx*a)));
        double[] x=new double[nx+1];
        for (int i=0;i<=side;i++) {
            x[i]=a*i/side;
            x[nx-i]=1-x[i];
        }
        for (int i=side+1;i<nx-side;i++) x[i]=a+fraction*(i-side)/(nx-2*side);
        return x;
    }

    static Model build(int mode, int nx, int ny) {
        Model m=ModelUtil.create("Model");
        m.component().create("c1",true);
        var c=m.component("c1");
        c.geom().create("g1",2);
        var g=c.geom("g1");
        double length=P[1], height=P[2];
        g.create("plate","Rectangle");
        g.feature("plate").set("size",new double[]{length,height});
        g.run();
        int bottom=edge(m,"bottom",0,length,0,0);
        int top=edge(m,"top",0,length,height,height);
        int left=edge(m,"left",0,0,0,height);
        edge(m,"right",length,length,0,height);
        c.cpl().create("areaInt","Integration");
        c.cpl("areaInt").selection().all();
        c.cpl().create("peak","Maximum");
        c.cpl("peak").selection().all();
        c.cpl("peak").set("points","lagrange");
        c.cpl("peak").set("lagrange","6");

        c.mesh().create("mesh1");
        var mesh=c.mesh("mesh1");
        mesh.create("base","Map");
        var map=mesh.feature("base");
        map.selection().geom("g1",2);
        map.selection().all();
        map.create("nx","Distribution");
        var xgrid=map.feature("nx");
        xgrid.selection().set(bottom);
        if (mode!=flow && P[9]<1) {
            xgrid.set("explicit",positions(nx,P[9]));
        } else {
            xgrid.set("numelem",nx);
            xgrid.set("equidistant","on");
        }
        map.create("ny","Distribution");
        map.feature("ny").selection().set(left);
        map.feature("ny").set("numelem",ny);
        map.feature("ny").set("equidistant","on");
        mesh.run();
        if (mesh.getNumElem("quad")!=(long)nx*ny)
            throw new IllegalStateException("Unexpected quadrilateral count");

        m.param().set("pmL",length);
        m.param().set("pmH",height);
        m.param().set("pmK",P[5]);
        m.param().set("pmQ",P[6]);
        m.param().set("pmFilm",P[7]);
        m.param().set("pmIn",P[8]);
        m.param().set("pmFraction",P[9]);
        m.param().set("pmDp",P[10]);
        m.param().set("pmMu",P[11]);
        m.param().set("pmCv",P[12]);
        c.variable().create("vars");
        var v=c.variable("vars");
        c.physics().create("pde","CoefficientFormPDE","g1");
        var pde=c.physics("pde");
        var eq=pde.feature("cfeq1");
        pde.prop("ShapeProperty").set("order",2);
        if (mode==flow) {
            // Fully developed channel. Zero axial gradients at both ends.
            pde.label("Axial velocity (m/s), constant pressure gradient");
            eq.set("c","pmMu*1[m^2]");
            eq.set("f","pmDp/pmL");
            pde.create("walls","DirichletBoundary",1);
            pde.feature("walls").selection().set(bottom,top);
            pde.feature("walls").set("r","0");
            v.set("pmValue","u");
        } else {
            pde.label("Temperature rise (K)");
            v.set("pmValue","pmIn+u");
            v.set("pmFlux","if(abs(2*x/1[m]-pmL)<=pmFraction*pmL,pmQ,0)");
            eq.set("c","pmK*1[m^2]");
            eq.set("f","0");
            pde.create("heater","FluxBoundary",1);
            pde.feature("heater").selection().set(bottom);
            pde.feature("heater").set("g","pmFlux*1[m]");
            if (mode==conduction) {
                pde.create("film","FluxBoundary",1);
                pde.feature("film").selection().set(top);
                pde.feature("film").set("q","pmFilm*1[m]");
            } else {
                // Prescribed laminar profile. Zero inlet total excess-enthalpy
                // flux (Danckwerts) and zero diffusive flux at the outlet.
                v.set("pmU","pmDp*(y/1[m])*(pmH-y/1[m])/(2*pmMu*pmL)");
                eq.set("be",new String[]{"pmCv*pmU*1[m]","0"});
                pde.create("feed","FluxBoundary",1);
                pde.feature("feed").selection().set(left);
                pde.feature("feed").set("q","pmCv*pmU*1[m]");
            }
        }
        m.study().create("std1");
        m.study("std1").create("stat","Stationary");
        return m;
    }

    static void sample(Model m, int sx, int sy) throws IOException {
        double[][] xy=new double[2][sx*sy];
        for (int j=0;j<sy;j++) for (int i=0;i<sx;i++) {
            xy[0][j*sx+i]=P[1]*i/(sx-1);
            xy[1][j*sx+i]=P[2]*j/(sy-1);
        }
        m.result().numerical().create("field","Interp");
        var field=m.result().numerical("field");
        field.set("expr",new String[]{"pmValue"});
        field.setInterpolationCoordinates(xy);
        double[] values=field.getData()[0][0];
        if (values.length!=sx*sy) throw new IllegalStateException("Incomplete field");
        try (var out=new BufferedWriter(new FileWriter("field.csv"))) {
            out.write("x_m,y_m,value\n");
            for (int i=0;i<values.length;i++) {
                if (!Double.isFinite(values[i])) throw new IllegalStateException("Invalid sample");
                out.write(xy[0][i]+","+xy[1][i]+","+values[i]+"\n");
            }
        }
    }

    static void solve() throws Exception {
        int mode=(int)P[0], nx=(int)P[3], ny=(int)P[4];
        if (mode<conduction || mode>channel) throw new IllegalArgumentException("Unknown model");
        Model m=build(mode,nx,ny);
        m.study("std1").run();
        m.result().numerical().create("check","EvalGlobal");
        m.result().numerical("check").set("expr",new String[]{
            "peak(pmValue)","areaInt(pmValue)/areaInt(1)",
            mode==flow ? "leftInt(u)/1[m]" : "bottomInt(pmFlux)/1[m]",
            mode==flow ? "rightInt(u)/1[m]" : mode==conduction ?
                "topInt(pmFilm*u)/1[m]" : "rightInt(pmCv*pmU*u)/1[m]",
            mode==flow ? "rightInt(u)/rightInt(1)" : mode==conduction ?
                "topInt(pmValue)/topInt(1)" : "rightInt(pmU*pmValue)/rightInt(pmU)"});
        double[][] metrics=m.result().numerical("check").getReal();
        int sx=Math.min(nx,128)+1, sy=Math.min(ny,64)+1;
        sample(m,sx,sy);
        // Keep a full-resolution visualization available when reopening the MPH.
        m.result().create("pg1","PlotGroup2D");
        var plot=m.result("pg1");
        plot.label(mode==flow ? "Axial velocity (m/s)" : "Temperature (degC)");
        plot.create("surf1","Surface");
        plot.feature("surf1").set("expr","pmValue");
        plot.feature("surf1").set("descr",plot.label());
        m.save("result.mph");
        String line="PMMACRO "+mode+" "+nx+" "+ny+" "+m.component("c1").mesh("mesh1").getNumElem("quad")+" "+sx+" "+sy;
        for (double[] metric:metrics) line+=" "+metric[0];
        System.out.println(line);
        ModelUtil.remove("Model");
    }

    public static void main(String[] args) {
        int status=1;
        try {
            ModelUtil.initStandalone(false);
            System.out.println("PM_THREADS "+Runtime.getRuntime().availableProcessors());
            solve();
            ModelUtil.disconnect();
            System.out.println("PMMACRO_END");
            status=0;
        } catch (Exception ex) {
            ex.printStackTrace();
        }
        System.exit(status);
    }
}
