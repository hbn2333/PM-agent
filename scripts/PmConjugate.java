import com.comsol.model.*;
import com.comsol.model.util.*;

/* Steady LTE model, SI coefficients. One half in x; y follows the water flow.
   The PDE unknown u is the temperature rise above the feed in kelvins. */
public class PmConjugate {
    static final double[] P={ /*PM_INPUTS_SI*/ };

    static int entity(Model m, String name, int dim, double xmin, double xmax,
                      double ymin, double ymax, double zmin, double zmax) {
        double tol=1e-8;
        m.component("c1").selection().create(name,"Box");
        var sel=m.component("c1").selection(name);
        sel.set("entitydim",dim);
        sel.set("condition","allvertices");
        sel.set("xmin",xmin-tol);
        sel.set("xmax",xmax+tol);
        sel.set("ymin",ymin-tol);
        sel.set("ymax",ymax+tol);
        sel.set("zmin",zmin-tol);
        sel.set("zmax",zmax+tol);
        int[] ids=sel.entities();
        if (ids.length!=1) throw new IllegalStateException("Invalid selection "+name);
        return ids[0];
    }

    static void coupling(Model m, String name, String type, int face) {
        m.component("c1").cpl().create(name,type);
        var op=m.component("c1").cpl(name);
        op.selection().geom("g1",2);
        op.selection().set(face);
        if (type.equals("Maximum")) {
            op.set("points","lagrange");
            op.set("lagrange","6");
        }
    }

    static Model setup(int n, boolean pulse) {
        double side=P[0], half=side/2, face=P[1], depth=P[2], top=face+depth;
        Model m=ModelUtil.create("Model");
        m.component().create("c1",true);
        var c=m.component("c1");
        c.geom().create("g1",3);
        var g=c.geom("g1");
        g.create("cu","Block");
        g.feature("cu").set("size",new double[]{half,side,face});
        g.create("foam","Block");
        g.feature("foam").set("size",new double[]{half,side,depth});
        g.feature("foam").set("pos",new double[]{0,0,face});
        g.run();
        int cu=entity(m,"copper",3,0,half,0,side,0,face);
        int foam=entity(m,"saturated",3,0,half,0,side,face,top);
        int bottom=entity(m,"bottom",2,0,half,0,side,0,0);
        int contact=entity(m,"contact",2,0,half,0,side,face,face);
        int inlet=entity(m,"feed",2,0,half,0,0,face,top);
        int outlet=entity(m,"outlet",2,0,half,side,side,face,top);
        int xedge=entity(m,"width",1,0,half,0,0,0,0);
        int yedge=entity(m,"length",1,0,0,0,side,0,0);

        c.mesh().create("mesh1");
        var mesh=c.mesh("mesh1");
        mesh.create("base","Map");
        var map=mesh.feature("base");
        map.selection().set(bottom);
        map.create("nx","Distribution");
        map.feature("nx").selection().set(xedge);
        map.feature("nx").set("numelem",n/2);
        map.feature("nx").set("equidistant","on");
        map.create("ny","Distribution");
        map.feature("ny").selection().set(yedge);
        map.feature("ny").set("numelem",n);
        map.feature("ny").set("equidistant","on");
        int nc=n/16, nf=6*nc;
        mesh.create("sheet","Sweep");
        mesh.feature("sheet").selection().set(cu);
        mesh.feature("sheet").selection("sourceface").set(bottom);
        mesh.feature("sheet").create("count","Distribution");
        mesh.feature("sheet").feature("count").set("numelem",nc);
        mesh.create("water","Sweep");
        mesh.feature("water").selection().set(foam);
        mesh.feature("water").selection("sourceface").set(contact);
        mesh.feature("water").create("grade","Distribution");
        double[] levels=new double[nf+1];
        for(int i=0;i<=nf;++i) levels[i]=Math.expm1(3.0*i/nf)/Math.expm1(3);
        mesh.feature("water").feature("grade").set("explicit",levels);
        mesh.run();
        if (mesh.getNumElem("hex")!=n*n/2*(nc+nf))
            throw new IllegalStateException("Unexpected hexahedron count");

        m.param().set("pmL",side);
        m.param().set("pmZ",face);
        m.param().set("pmU",P[3]/(side*depth));
        m.param().set("pmIn",P[4]);
        m.param().set("pmW",P[5]);
        m.param().set("pmMu",P[6]);
        m.param().set("pmCu",P[7]);
        m.param().set("pmCv",P[8]);
        m.param().set("pmK",P[9]);
        m.param().set("pmKe",P[11]);
        m.param().set("pmF",1.0);
        c.variable().create("vars");
        var v=c.variable("vars");
        v.set("pmVy",pulse ? "pmU" : "-pmK/pmMu*pmPy*1[m]");
        v.set("pmFlux","if((x/1[m]<pmL*pmF/2)&&(abs(y/1[m]-pmL/2)<pmL*pmF/2),pmW/(pmL*pmF)^2,0)");
        v.set("pmT","pmIn+u");
        c.physics().create("heat","CoefficientFormPDE","g1");
        var heat=c.physics("heat");
        heat.label("LTE temperature rise - copper and saturated foam");
        var eq=heat.feature("cfeq1");
        eq.set("c","if(z/1[m]<pmZ,pmCu,pmKe)*1[m^2]");
        eq.set("f","0");
        eq.set("be",new String[]{"0","if(z/1[m]<pmZ,0,pmCv*pmVy)*1[m]","0"});
        heat.create("heated","FluxBoundary",2);
        heat.feature("heated").selection().set(bottom);
        heat.feature("heated").set("g","pmFlux*1[m]");
        // Danckwerts feed: Cv*Vy*u - ke*uy = 0. All other faces have
        // zero normal conduction, including the downstream outflow.
        heat.create("feed","FluxBoundary",2);
        heat.feature("feed").selection().set(inlet);
        heat.feature("feed").set("q","pmCv*pmVy*1[m]");
        coupling(m,"hottest","Maximum",bottom);
        coupling(m,"baseInt","Integration",bottom);
        coupling(m,"inInt","Integration",inlet);
        coupling(m,"outInt","Integration",outlet);
        m.study().create("std1");
        if (pulse) {
            // Freeze the established unidirectional Darcy field. The thermal
            // step starts from uniform feed temperature and has no startup flow.
            m.param().set("pmCcu",P[13]);
            m.param().set("pmCfoam",P[14]);
            v.set("pmCapacity","if(z/1[m]<pmZ,pmCcu,pmCfoam)");
            eq.set("da","pmCapacity*1[s]");
            c.cpl().create("stored","Integration");
            c.cpl("stored").selection().all();
            m.study("std1").create("time","Transient");
            return m;
        }
        // Darcy pressure in Pa, solved only in the porous volume. Prescribe
        // the superficial inflow; zero gauge pressure at the outlet.
        c.physics().create("darcy","CoefficientFormPDE","g1",new String[]{"pmP"});
        var pressure=c.physics("darcy");
        pressure.label("Darcy pressure - saturated foam only");
        pressure.selection().set(foam);
        pressure.prop("ShapeProperty").set("order",1);
        pressure.feature("cfeq1").set("c","pmK/pmMu*1[m^2]");
        pressure.feature("cfeq1").set("f","0");
        pressure.create("feed","FluxBoundary",2);
        pressure.feature("feed").selection().set(inlet);
        pressure.feature("feed").set("g","pmU*1[m]");
        pressure.create("zero","DirichletBoundary",2);
        pressure.feature("zero").selection().set(outlet);
        pressure.feature("zero").set("r","0");
        pressure.feature("init1").set("pmP","0.5*pmMu*pmU*(pmL-y/1[m])/pmK");
        m.study("std1").create("stat","Stationary");
        return m;
    }

    static void solve(int n) throws Exception {
        Model m=setup(n,false);
        for (int arm=0;arm<2;++arm) {
            m.param().set("pmK",P[9+arm]);
            m.param().set("pmKe",P[11+arm]);
            for (double f:new double[]{1.0,0.5}) {
                m.param().set("pmF",f);
                m.study("std1").run();
                if (arm==0 && f==1) {
                    m.result().numerical().create("check","EvalGlobal");
                    m.result().numerical("check").set("expr",new String[]{
                        "hottest(pmT)","baseInt(pmT)/baseInt(1)",
                        "outInt(pmT*pmVy)/outInt(pmVy)",
                        "inInt(pmP)/inInt(1)-outInt(pmP)/outInt(1)",
                        "2*outInt(pmVy)/1[m^2]","2*baseInt(pmFlux)/1[m^2]"});
                }
                double[][] r=m.result().numerical("check").getReal();
                String line="PMCHT "+n+" "+arm+" "+f;
                for(double[] value:r) line+=" "+value[0];
                System.out.println(line);
                System.out.flush();
                if(n==32 && f==0.5) m.save(arm==0 ? "a.mph" : "result.mph");
            }
        }
        ModelUtil.remove("Model");
    }

    static void pulse(int n) throws Exception {
        Model m=setup(n,true);
        int steps=64;
        double dt=P[16]/steps;
        StringBuilder times=new StringBuilder("0");
        for(int i=1;i<=steps;++i) times.append(" ").append(dt*i);
        m.study("std1").feature("time").set("tlist",times.toString());
        m.param().set("pmF",0.5);
        for(int arm=0;arm<2;++arm) {
            m.param().set("pmKe",P[11+arm]);
            m.param().set("pmCfoam",P[14+arm]);
            if(arm==0) {
                m.study("std1").createAutoSequences("all");
                var time=m.sol("sol1").feature("t1");
                time.set("consistent","off");
                time.set("tstepsbdf","manual");
                time.set("timestepbdf",Double.toString(dt));
                time.set("maxorder",2);
            }
            m.sol("sol1").runAll();
            if(arm==0) {
                m.result().numerical().create("pulse","EvalGlobal");
                m.result().numerical("pulse").set("expr",new String[]{
                    "t/1[s]","hottest(pmT)","2*stored(pmCapacity*u)/1[m^3]",
                    "2*outInt(pmCv*pmVy*u)/1[m^2]"});
            }
            double[][] r=m.result().numerical("pulse").getReal();
            if (r[0].length!=steps+1) throw new IllegalStateException("Missing transient data");
            double energy=0;
            for(int i=0;i<=steps;++i) {
                if (Math.abs(r[0][i]-dt*i)>1e-9) throw new IllegalStateException("Unexpected time");
                energy+=(i==0 || i==steps ? 1 : i%2==0 ? 2 : 4)*r[3][i];
                System.out.println("PMTRACE "+n+" "+arm+" "+i+" "+r[0][i]+" "+r[1][i]+" "+r[2][i]+" "+r[3][i]);
            }
            System.out.println("PMPEAK "+n+" "+arm+" "+P[16]+" "+r[1][steps]+" "+r[2][steps]+" "+energy*dt/3);
            System.out.flush();
            if(n==32) m.save(arm==0 ? "pulse-a.mph" : "pulse-b.mph");
        }
        ModelUtil.remove("Model");
    }

    public static void main(String[] args) {
        int status=1;
        try {
            ModelUtil.initStandalone(false);
            for (int n:new int[]{16,32}) solve(n);
            for (int n:new int[]{16,32}) pulse(n);
            ModelUtil.disconnect();
            System.out.println("PMCHT_END");
            System.out.flush();
            status=0;
        } catch (Exception ex) {
            ex.printStackTrace();
        }
        System.exit(status);
    }
}
