package oop.practice;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

class ShapeTest {
    @Test
    void computesCircleArea() {
        Shape circle = new Circle(2);

        assertEquals(4 * Math.PI, circle.area(), 1e-12);
    }

    @Test
    void computesRectangleArea() {
        Shape rectangle = new Rectangle(3, 4);

        assertEquals(12.0, rectangle.area());
    }

    @ParameterizedTest
    @ValueSource(doubles = {0.0, -1.0, Double.NaN, Double.POSITIVE_INFINITY})
    void rejectsInvalidRadius(double radius) {
        assertThrows(IllegalArgumentException.class, () -> new Circle(radius));
    }

    @ParameterizedTest
    @ValueSource(doubles = {0.0, -1.0, Double.NaN, Double.POSITIVE_INFINITY})
    void rejectsInvalidWidth(double width) {
        assertThrows(IllegalArgumentException.class, () -> new Rectangle(width, 4));
    }

    @ParameterizedTest
    @ValueSource(doubles = {0.0, -1.0, Double.NaN, Double.POSITIVE_INFINITY})
    void rejectsInvalidHeight(double height) {
        assertThrows(IllegalArgumentException.class, () -> new Rectangle(3, height));
    }
}
