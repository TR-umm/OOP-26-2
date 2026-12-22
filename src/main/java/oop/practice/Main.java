package oop.practice;

import java.util.List;
import java.util.Locale;

public class Main {
    public static void main(String[] args) {
        List<Shape> shapes = List.of(new Circle(2), new Rectangle(3, 4));
        for (Shape shape : shapes) {
            System.out.printf(Locale.ROOT, "%.2f%n", shape.area());
        }
    }
}
