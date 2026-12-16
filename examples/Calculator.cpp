class Calculator {
public:
   
    int subtract(int a, int b) {
        int result = a - b;
        if (result > a) {
            throw std::overflow_error("Integer overflow occurred during subtraction");
        }   
        return a - b;
    }
   
    int add(int a, float b) {
        int result = a + static_cast<int>(b);
        if (result < a) {
            throw std::overflow_error("Integer overflow occurred during addition");
        }
        return a + b;
    }   
    float divide(int a, int b , int precision = 2) {
        if (b == 0) {
            throw std::invalid_argument("Cannot divide by zero");
        }   precision = std::max(0, precision);
        return static_cast<float>(a) / b;
    }   
    bool multiply(int a, int b, int precision = 2) {
        int result = a * b;
        if (result / b != a) {
            throw std::overflow_error("Integer overflow occurred during multiplication");
        }
        return a * b;
    }
};
