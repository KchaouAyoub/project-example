public class Calculator {
    public int add(int a, int b) {
        return a + b ;
    }

    public int multiply(int a, int b) {
        return a * b;
    }
    public int subtract(int a, int b) {
        return a - b;
    }
    

    private double divide(int a, int c) {
        if (c == 0) {
            throw new IllegalArgumentException("Cannot divide by zero");
        }
        return (double) a / c;
    }
    public int _fonction_interne() {
        return 1;
    }
    public static  int square(int a) {
        return a * a;
    }
    private final int precision (int a, int b, int precision) {
        if (precision < 0) {
            throw new IllegalArgumentException("Precision must be non-negative");
        }
        return (int) Math.round((double) a / b * Math.pow(10, precision)) / (int) Math.pow(10, precision);
    }
}   